import json
import logging
from collections.abc import Callable

import httpx
import pytest

from coderag.config import MissingSettingError, Settings
from coderag.embed.base import Embedder, EmbeddingError
from coderag.embed.limits import RateLimiter
from coderag.embed.voyage import VoyageEmbedder, _stated_limits

KEY = "pa-test-secret-key-123"
DIM = 256


def words(count: int) -> str:
    """A text of `count` pieces (see embed.tokens): about count / 1.2 cautious tokens."""
    return "w " * count


def answer(request: httpx.Request, tokens_per_text: int = 10, dim: int = DIM) -> httpx.Response:
    """A good answer: vector i of a text is [i, i, i, i], in the order asked."""
    texts = json.loads(request.content)["input"]
    data = [
        {"object": "embedding", "embedding": [float(i)] * dim, "index": i}
        for i in range(len(texts))
    ]
    usage = {"total_tokens": tokens_per_text * len(texts)}
    return httpx.Response(200, json={"object": "list", "data": data, "model": "m", "usage": usage})


class Server:
    """A fake service: the requests it got, and what it answers to each (a function or a list)."""

    def __init__(self, replies: Callable[[int, httpx.Request], httpx.Response] = None) -> None:
        self.requests: list[httpx.Request] = []
        self._replies = replies or (lambda n, request: answer(request))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self._replies(len(self.requests) - 1, request)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


class Sleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def make(server: Server, sleeper: Sleeper | None = None, **options) -> VoyageEmbedder:
    options.setdefault("dim", DIM)
    options.setdefault("rate_limiter", RateLimiter(10**6, 10**9))  # tests do not wait
    return VoyageEmbedder(
        KEY,
        client=httpx.Client(transport=httpx.MockTransport(server)),
        sleep=sleeper or Sleeper(),
        **options,
    )


def test_it_is_an_embedder_with_the_model_and_dimension_given():
    embedder = make(Server(), model="voyage-code-3", dim=256)

    assert isinstance(embedder, Embedder)
    assert (embedder.model, embedder.dim) == ("voyage-code-3", 256)


# --- the request ---------------------------------------------------------------------------


def test_a_document_request_has_the_documented_shape():
    server = Server()

    make(server).embed_documents(["alpha", "beta"])

    (request,) = server.requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert server.bodies()[0] == {
        "input": ["alpha", "beta"],
        "model": "voyage-code-3",
        "input_type": "document",
        "truncation": True,
        "output_dimension": DIM,
        "output_dtype": "float",
    }


def test_documents_and_queries_are_sent_with_their_own_input_type():
    server = Server()
    embedder = make(server)

    embedder.embed_documents(["how do I include a router"])
    embedder.embed_query("how do I include a router")

    assert [body["input_type"] for body in server.bodies()] == ["document", "query"]
    assert server.bodies()[1]["input"] == ["how do I include a router"]


def test_the_model_and_dimension_of_the_embedder_are_in_the_request():
    server = Server()

    make(server, model="voyage-3-large", dim=DIM).embed_query("x")

    assert server.bodies()[0]["model"] == "voyage-3-large"
    assert server.bodies()[0]["output_dimension"] == DIM


def test_a_dimension_the_model_does_not_give_is_refused_at_once():
    with pytest.raises(ValueError, match="1024"):
        VoyageEmbedder(KEY, model="voyage-code-3", dim=300)


# --- the answer ----------------------------------------------------------------------------


def test_vectors_come_back_in_the_order_of_the_texts_even_if_the_answer_is_shuffled():
    def shuffled(n, request):
        reply = answer(request)
        payload = reply.json()
        payload["data"].reverse()
        return httpx.Response(200, json=payload)

    vectors = make(Server(shuffled)).embed_documents(["a", "b", "c"])

    assert [v[0] for v in vectors] == [0.0, 1.0, 2.0]


def test_a_query_gives_one_vector():
    assert make(Server()).embed_query("x") == [0.0] * DIM


def test_no_texts_means_no_request_and_no_vectors():
    server = Server()
    embedder = make(server)

    assert embedder.embed_documents([]) == []
    assert server.requests == []
    assert embedder.stats.calls == 1


def test_an_empty_text_is_refused_before_anything_is_sent():
    server = Server()

    with pytest.raises(EmbeddingError, match="text 1 is empty"):
        make(server).embed_documents(["fine", "  "])

    assert server.requests == []


def test_a_vector_of_the_wrong_size_is_an_error():
    server = Server(lambda n, request: answer(request, dim=DIM + 1))

    with pytest.raises(EmbeddingError, match="expected 256"):
        make(server).embed_query("x")


def test_a_wrong_number_of_vectors_is_an_error():
    def too_few(n, request):
        payload = answer(request).json()
        payload["data"].pop()
        return httpx.Response(200, json=payload)

    with pytest.raises(EmbeddingError, match="1 vectors for 2 texts"):
        make(Server(too_few)).embed_documents(["a", "b"])


@pytest.mark.parametrize("payload", [{"unexpected": 1}, {"data": [], "usage": "x"}, [1, 2]])
def test_an_answer_of_another_shape_is_an_error(payload):
    server = Server(lambda n, request: httpx.Response(200, json=payload))

    with pytest.raises(EmbeddingError, match="unexpected answer"):
        make(server).embed_query("x")


def test_an_answer_that_is_not_json_is_an_error():
    server = Server(lambda n, request: httpx.Response(200, text="<html>"))

    with pytest.raises(EmbeddingError, match="unexpected answer"):
        make(server).embed_query("x")


# --- batches -------------------------------------------------------------------------------


def test_many_texts_go_out_in_several_requests_and_come_back_in_order():
    server = Server()
    texts = [f"text {i}" for i in range(5)]

    vectors = make(server, max_batch_texts=2).embed_documents(texts)

    assert [body["input"] for body in server.bodies()] == [texts[0:2], texts[2:4], texts[4:5]]
    # The fake service numbers vectors inside a request, so each request restarts at 0.
    assert [v[0] for v in vectors] == [0.0, 1.0, 0.0, 1.0, 0.0]


def test_the_token_budget_also_cuts_requests():
    server = Server()
    texts = [words(120)] * 4  # 100 cautious tokens each

    make(server, max_batch_texts=100, max_batch_tokens=250).embed_documents(texts)

    assert [len(body["input"]) for body in server.bodies()] == [2, 2]


def test_the_counters_use_the_tokens_the_service_reports():
    server = Server(lambda n, request: answer(request, tokens_per_text=7))
    embedder = make(server, max_batch_texts=2)

    embedder.embed_documents(["a", "b", "c"])
    embedder.embed_query("d")

    stats = embedder.stats
    assert (stats.calls, stats.requests, stats.texts, stats.tokens, stats.retries) == (
        2,
        3,
        4,
        28,
        0,
    )


# --- retries -------------------------------------------------------------------------------


def test_a_rate_limit_answer_is_tried_again_after_a_wait():
    def replies(n, request):
        return httpx.Response(429, json={"detail": "slow down"}) if n < 2 else answer(request)

    server, sleeper = Server(replies), Sleeper()
    embedder = make(server, sleeper)

    vectors = embedder.embed_documents(["a"])

    assert len(vectors) == 1
    assert len(server.requests) == 3
    assert embedder.stats.retries == 2
    assert embedder.stats.requests == 1  # only the answered request counts
    # The first wait is between 0.5 and 1 s, the second between 1 and 2 s.
    assert 0.5 <= sleeper.delays[0] <= 1.0
    assert 1.0 <= sleeper.delays[1] <= 2.0


@pytest.mark.parametrize("status", [500, 502, 503, 504])
def test_server_errors_are_tried_again(status):
    server = Server(lambda n, r: httpx.Response(status) if n == 0 else answer(r))
    embedder = make(server)

    embedder.embed_query("a")

    assert len(server.requests) == 2 and embedder.stats.retries == 1


def test_a_connection_error_is_tried_again():
    server = Server(lambda n, r: httpx.ConnectError("boom") if n == 0 else answer(r))

    make(server).embed_query("a")

    assert len(server.requests) == 2


def test_a_timeout_is_tried_again():
    server = Server(lambda n, r: httpx.ReadTimeout("slow") if n == 0 else answer(r))

    make(server).embed_query("a")

    assert len(server.requests) == 2


def test_the_wait_the_service_asks_for_is_used():
    def replies(n, request):
        return httpx.Response(429, headers={"Retry-After": "7"}) if n == 0 else answer(request)

    sleeper = Sleeper()

    make(Server(replies), sleeper).embed_query("a")

    assert sleeper.delays == [7.0]


def test_a_very_long_wait_is_cut():
    def replies(n, request):
        return httpx.Response(429, headers={"Retry-After": "99999"}) if n == 0 else answer(request)

    sleeper = Sleeper()

    make(Server(replies), sleeper).embed_query("a")

    assert sleeper.delays == [120.0]


def test_a_retry_after_that_is_not_a_number_is_ignored():
    def replies(n, request):
        reply = httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
        return reply if n == 0 else answer(request)

    sleeper = Sleeper()

    make(Server(replies), sleeper).embed_query("a")

    assert 0.5 <= sleeper.delays[0] <= 1.0


def test_it_gives_up_after_the_retries_and_says_so():
    server = Server(lambda n, r: httpx.Response(503, json={"detail": "busy"}))
    sleeper = Sleeper()

    with pytest.raises(EmbeddingError, match=r"Voyage API error 503: busy; gave up after 4 tries"):
        make(server, sleeper, max_retries=3).embed_query("a")

    assert len(server.requests) == 4
    assert len(sleeper.delays) == 3


def test_with_no_retries_the_first_failure_is_final():
    server = Server(lambda n, r: httpx.Response(429))

    with pytest.raises(EmbeddingError, match="gave up after 1 tries"):
        make(server, max_retries=0).embed_query("a")

    assert len(server.requests) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_other_errors_are_not_tried_again(status):
    server = Server(lambda n, r: httpx.Response(status, json={"detail": "no good"}))
    sleeper = Sleeper()

    with pytest.raises(EmbeddingError, match=f"Voyage API error {status}"):
        make(server, sleeper).embed_query("a")

    assert len(server.requests) == 1 and sleeper.delays == []


# --- the rate limit ------------------------------------------------------------------------


def test_every_request_waits_for_room_under_the_rate_limit():
    now = [0.0]
    waits: list[float] = []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(1, 10_000_000, clock=lambda: now[0], sleep=sleep)
    server = Server()

    make(server, rate_limiter=limiter, max_batch_texts=1).embed_documents(["a", "b", "c"])

    assert len(server.requests) == 3
    assert waits == [60.0, 60.0]  # one request a minute


def test_a_retried_request_asks_the_rate_limit_again():
    now = [0.0]
    waits: list[float] = []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(1, 10_000_000, clock=lambda: now[0], sleep=sleep)
    server = Server(lambda n, r: httpx.Response(503) if n == 0 else answer(r))

    make(server, rate_limiter=limiter).embed_query("a")

    assert waits == [60.0]


# --- limits the service states --------------------------------------------------------------

NOT_PAID = (
    "You have not yet added your payment method in the billing page and will have reduced "
    "rate limits of 3 RPM and 10K TPM. To unlock our standard rate limits, please add a payment"
)


def test_a_429_that_states_lower_limits_lowers_the_limits_in_use():
    limiter = RateLimiter(2_000, 3_000_000, clock=lambda: 0.0, sleep=lambda s: None)
    server = Server(
        lambda n, r: httpx.Response(429, json={"detail": NOT_PAID}) if n == 0 else answer(r)
    )

    make(server, rate_limiter=limiter).embed_query("a")

    assert (limiter.requests_per_minute, limiter.tokens_per_minute) == (3, 10_000)


def ticking_limiter(requests: int, tokens: int) -> RateLimiter:
    """A rate limiter on a fake clock that sleeping moves forward (so waiting never hangs)."""
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    return RateLimiter(requests, tokens, clock=lambda: now[0], sleep=sleep)


def test_a_batch_that_no_longer_fits_the_stated_limit_is_cut_and_nothing_is_lost():
    # Four texts of about 3 000 cautious tokens each: 12 000 in one request, over 10K TPM.
    texts = [f"{i} " + words(3_600) for i in range(4)]
    limiter = ticking_limiter(2_000, 3_000_000)
    server = Server(
        lambda n, r: httpx.Response(429, json={"detail": NOT_PAID}) if n == 0 else answer(r)
    )
    embedder = make(server, rate_limiter=limiter)

    vectors = embedder.embed_documents(texts)

    sizes = [len(body["input"]) for body in server.bodies()]
    assert sizes == [4, 1, 1, 1, 1]  # the first is refused, then every text alone
    sent = [t for body in server.bodies()[1:] for t in body["input"]]
    assert sent == texts  # every text once, in order
    assert len(vectors) == 4
    assert embedder.stats.texts == 4 and embedder.stats.requests == 4


def test_the_budget_of_the_next_requests_follows_the_stated_limit():
    texts = [f"{i} " + words(3_600) for i in range(6)]  # about 3 000 tokens each
    limiter = ticking_limiter(2_000, 3_000_000)
    server = Server(
        lambda n, r: httpx.Response(429, json={"detail": NOT_PAID}) if n == 0 else answer(r)
    )

    make(server, rate_limiter=limiter).embed_documents(texts)

    assert [len(b["input"]) for b in server.bodies()] == [6, 1, 1, 1, 1, 1, 1]


def test_a_request_takes_at_most_a_third_of_a_minutes_tokens():
    # G18: on 10K tokens a minute a request of ~8 000 tokens was refused on an empty window,
    # so the batches are cut at a third of the minute (3 333 cautious tokens).
    texts = [f"{i} " + words(1_200) for i in range(8)]  # about 1 000 cautious tokens each
    server = Server()

    make(server, rate_limiter=ticking_limiter(3, 10_000)).embed_documents(texts)

    sizes = [len(body["input"]) for body in server.bodies()]
    assert sum(sizes) == 8 and max(sizes) == 3


def test_a_refused_request_gives_its_tokens_back_to_the_rate_limit():
    now = [0.0]
    waits: list[float] = []

    def sleep(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(100, 10_000, clock=lambda: now[0], sleep=sleep)
    server = Server(lambda n, r: httpx.Response(503) if n == 0 else answer(r))

    # About 8 000 cautious tokens: two of them in a minute would not fit under 10 000.
    make(server, rate_limiter=limiter).embed_query(words(9_600))

    assert len(server.requests) == 2
    assert waits == []


def test_a_429_without_numbers_changes_no_limit():
    limiter = RateLimiter(2_000, 3_000_000, clock=lambda: 0.0, sleep=lambda s: None)
    server = Server(
        lambda n, r: httpx.Response(429, json={"detail": "slow down"}) if n == 0 else answer(r)
    )

    make(server, rate_limiter=limiter).embed_query("a")

    assert (limiter.requests_per_minute, limiter.tokens_per_minute) == (2_000, 3_000_000)


def test_stated_limits_are_read_from_the_message():
    assert _stated_limits(NOT_PAID) == (3, 10_000)
    assert _stated_limits("limits of 2,000 RPM and 3M TPM") == (2_000, 3_000_000)
    assert _stated_limits("3 rpm") == (3, None)
    assert _stated_limits("10K tpm") == (None, 10_000)
    assert _stated_limits("slow down") == (None, None)


def test_the_default_limits_are_those_of_an_account_without_a_payment_method():
    embedder = VoyageEmbedder(KEY, client=httpx.Client(transport=httpx.MockTransport(Server())))

    assert (embedder._limiter.requests_per_minute, embedder._limiter.tokens_per_minute) == (
        3,
        10_000,
    )


# --- the key stays secret ------------------------------------------------------------------


def test_the_key_is_not_in_the_repr():
    assert KEY not in repr(make(Server()))
    assert KEY not in str(make(Server()))


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(401, json={"detail": f"Provided API key is invalid: {KEY}"}),
        httpx.Response(400, json={"detail": f"bad request for {KEY}"}),
        httpx.Response(503, json={"detail": f"down {KEY}"}),
    ],
)
def test_the_key_is_not_in_an_error_even_if_the_service_repeats_it(reply):
    server = Server(lambda n, r: reply)

    with pytest.raises(EmbeddingError) as error:
        make(server, max_retries=1).embed_query("a")

    assert KEY not in str(error.value)
    assert "***" in str(error.value)


def test_a_401_tells_where_the_key_comes_from():
    server = Server(lambda n, r: httpx.Response(401, json={"detail": "invalid"}))

    with pytest.raises(EmbeddingError, match="check VOYAGE_API_KEY"):
        make(server).embed_query("a")


def test_the_key_is_not_in_the_logs(caplog):
    caplog.set_level(logging.DEBUG, logger="coderag.embed")
    server = Server(lambda n, r: httpx.Response(503, json={"detail": KEY}) if n == 0 else answer(r))

    make(server).embed_documents(["a"])

    assert caplog.records
    assert KEY not in caplog.text


# --- the log of a call ---------------------------------------------------------------------


def test_a_call_logs_its_tokens_and_the_estimated_cost(caplog):
    caplog.set_level(logging.INFO, logger="coderag.embed")
    server = Server(lambda n, r: answer(r, tokens_per_text=50_000))

    make(server, max_batch_texts=1).embed_documents(["a", "b"])

    (record,) = [r for r in caplog.records if r.levelno == logging.INFO]
    message = record.getMessage()
    assert "embedded 2 document text(s) with voyage-code-3" in message
    assert "100000 token(s)" in message
    assert "$0.0180" in message  # 100 000 tokens at 0.18 dollars per million
    assert "2 request(s)" in message


def test_a_model_without_a_price_logs_unknown_price(caplog):
    caplog.set_level(logging.INFO, logger="coderag.embed")

    make(Server(), model="voyage-3-large").embed_query("a")

    assert "unknown price" in caplog.text


def test_retries_are_logged_as_warnings(caplog):
    caplog.set_level(logging.INFO, logger="coderag.embed")
    server = Server(lambda n, r: httpx.Response(429) if n == 0 else answer(r))

    make(server).embed_query("a")

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "trying again" in warnings[0].getMessage()
    assert "1 retries" in caplog.text


# --- from the settings ---------------------------------------------------------------------


def test_from_settings_uses_the_model_dimension_and_retries_of_the_settings(monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", KEY)
    monkeypatch.setenv("VOYAGE_MODEL", "voyage-code-3")
    monkeypatch.setenv("EMBEDDING_DIM", "512")
    monkeypatch.setenv("VOYAGE_MAX_RETRIES", "2")

    with VoyageEmbedder.from_settings(Settings(_env_file=None)) as embedder:
        assert (embedder.model, embedder.dim) == ("voyage-code-3", 512)
        assert embedder._max_retries == 2
        assert KEY not in repr(embedder)


def test_from_settings_without_a_key_fails_with_the_name_of_the_setting(monkeypatch):
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)

    with pytest.raises(MissingSettingError, match="VOYAGE_API_KEY"):
        VoyageEmbedder.from_settings(Settings(_env_file=None))


def test_an_empty_key_is_refused():
    with pytest.raises(ValueError, match="empty"):
        VoyageEmbedder("")
