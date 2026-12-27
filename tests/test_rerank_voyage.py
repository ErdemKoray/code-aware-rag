import json
from collections.abc import Callable

import httpx
import pytest

from coderag.config import MissingSettingError, Settings
from coderag.embed.limits import RateLimiter
from coderag.rerank.base import Reranker, RerankError
from coderag.rerank.voyage import VoyageReranker

KEY = "pa-test-secret-key-123"


def answer(request: httpx.Request, tokens: int = 40) -> httpx.Response:
    """A good answer: the later the document, the higher its score, in best-first order."""
    count = len(json.loads(request.content)["documents"])
    data = [{"index": i, "relevance_score": (i + 1) / (count + 1)} for i in reversed(range(count))]
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": data,
            "model": "rerank-3",
            "usage": {"total_tokens": tokens},
        },
    )


class Server:
    def __init__(self, replies: Callable[[int, httpx.Request], httpx.Response] | None = None):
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


def make(server: Server, sleeper: Sleeper | None = None, **options) -> VoyageReranker:
    options.setdefault("rate_limiter", RateLimiter(10**6, 10**9))
    return VoyageReranker(
        KEY,
        client=httpx.Client(transport=httpx.MockTransport(server)),
        sleep=sleeper or Sleeper(),
        **options,
    )


def test_it_is_a_reranker_with_the_model_given():
    reranker = make(Server(), model="rerank-3-lite")

    assert isinstance(reranker, Reranker)
    assert reranker.model == "rerank-3-lite"


def test_the_request_has_the_documented_shape():
    server = Server()

    make(server).rerank("where is x", ["alpha", "beta"])

    (request,) = server.requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.voyageai.com/v1/rerank"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert server.bodies()[0] == {
        "query": "where is x",
        "documents": ["alpha", "beta"],
        "model": "rerank-3",
        "truncation": True,
        "return_documents": False,
    }


def test_the_scores_come_back_in_the_order_of_the_documents_not_of_the_answer():
    result = make(Server()).rerank("q", ["a", "b", "c"])

    assert result.scores == (0.25, 0.5, 0.75)  # the answer lists them best first
    assert result.tokens == 40 and not result.from_cache


def test_the_stats_count_requests_documents_and_tokens():
    reranker = make(Server())

    reranker.rerank("q", ["a", "b"])
    reranker.rerank("q", ["c"])

    stats = reranker.stats
    assert (stats.calls, stats.requests, stats.documents, stats.tokens) == (2, 2, 3, 80)


def test_the_seconds_are_those_of_the_call():
    ticks = iter([10.0, 10.75])
    reranker = make(Server(), clock=lambda: next(ticks))

    assert reranker.rerank("q", ["a"]).seconds == 0.75


def test_no_documents_send_nothing():
    server = Server()

    result = make(server).rerank("q", [])

    assert result.scores == () and server.requests == []


def test_empty_query_or_document_is_refused_before_a_request():
    server = Server()
    reranker = make(server)

    with pytest.raises(RerankError, match="query is empty"):
        reranker.rerank("  ", ["a"])
    with pytest.raises(RerankError, match="document 1 is empty"):
        reranker.rerank("q", ["a", " "])
    assert server.requests == []


def test_too_many_documents_are_refused():
    with pytest.raises(RerankError, match="1001 documents"):
        make(Server()).rerank("q", ["a"] * 1001)


def test_a_429_is_tried_again_after_the_wait_the_service_asked_for():
    def replies(n: int, request: httpx.Request) -> httpx.Response:
        if n == 0:
            return httpx.Response(429, headers={"Retry-After": "3"}, json={"detail": "slow down"})
        return answer(request)

    sleeper = Sleeper()
    reranker = make(Server(replies), sleeper)

    result = reranker.rerank("q", ["a"])

    assert result.scores == (0.5,)
    assert sleeper.delays == [3.0]
    assert (reranker.stats.requests, reranker.stats.retries) == (1, 1)


def test_a_429_that_states_lower_limits_lowers_the_limiter():
    def replies(n: int, request: httpx.Request) -> httpx.Response:
        if n == 0:
            return httpx.Response(429, json={"detail": "reduced rate limits of 3 RPM and 10K TPM"})
        return answer(request)

    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    limiter = RateLimiter(2000, 3_000_000, clock=lambda: now[0], sleep=sleep)
    make(Server(replies), rate_limiter=limiter).rerank("q", ["a"])

    assert (limiter.requests_per_minute, limiter.tokens_per_minute) == (3, 10_000)


def test_a_connection_error_is_tried_again_and_gives_up_after_the_tries():
    server = Server(lambda n, request: httpx.ConnectError("no route"))
    sleeper = Sleeper()

    with pytest.raises(RerankError, match="gave up after 3 tries"):
        make(server, sleeper, max_retries=2).rerank("q", ["a"])

    assert len(server.requests) == 3 and len(sleeper.delays) == 2


def test_a_refusal_that_cannot_pass_is_not_tried_again():
    server = Server(lambda n, request: httpx.Response(400, json={"detail": "bad request"}))

    with pytest.raises(RerankError, match="Voyage API error 400: bad request"):
        make(server).rerank("q", ["a"])

    assert len(server.requests) == 1


def test_the_key_never_shows_in_an_error_or_the_repr():
    server = Server(lambda n, request: httpx.Response(401, json={"detail": f"bad key {KEY}"}))
    reranker = make(server)

    with pytest.raises(RerankError) as caught:
        reranker.rerank("q", ["a"])

    assert KEY not in str(caught.value) and "check VOYAGE_API_KEY" in str(caught.value)
    assert KEY not in repr(reranker)


@pytest.mark.parametrize(
    "payload",
    [
        {"data": [{"index": 0}], "usage": {"total_tokens": 1}},
        {"data": [{"index": 0, "relevance_score": 0.5}]},
        {"data": [{"index": 5, "relevance_score": 0.5}], "usage": {"total_tokens": 1}},
        {"nothing": 1},
    ],
)
def test_an_answer_of_the_wrong_shape_is_an_error(payload):
    server = Server(lambda n, request: httpx.Response(200, json=payload))

    with pytest.raises(RerankError, match="unexpected answer"):
        make(server).rerank("q", ["a"])


def test_an_answer_that_misses_a_document_is_an_error():
    def replies(n: int, request: httpx.Request) -> httpx.Response:
        data = [{"index": 0, "relevance_score": 0.5}]
        return httpx.Response(200, json={"data": data, "usage": {"total_tokens": 3}})

    with pytest.raises(RerankError, match="scored 1 of 2"):
        make(Server(replies)).rerank("q", ["a", "b"])


def test_from_settings_needs_the_key_and_takes_the_model(monkeypatch):
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    with pytest.raises(MissingSettingError, match="VOYAGE_API_KEY"):
        VoyageReranker.from_settings(Settings(_env_file=None))

    monkeypatch.setenv("VOYAGE_API_KEY", KEY)
    monkeypatch.setenv("RERANK_MODEL", "rerank-3-lite")
    reranker = VoyageReranker.from_settings(Settings(_env_file=None))

    assert reranker.model == "rerank-3-lite"
    reranker.close()


@pytest.mark.parametrize(
    ("voyage", "expected"),
    [
        ((2000, 3_000_000), (2000, 2_000_000)),  # an account with a payment method
        ((3, 10_000), (3, 10_000)),  # an account without: the lower limits stay
    ],
)
def test_the_limiter_takes_the_lower_of_the_embedding_and_the_rerank_limits(
    monkeypatch, voyage, expected
):
    monkeypatch.setenv("VOYAGE_API_KEY", KEY)
    monkeypatch.setenv("VOYAGE_REQUESTS_PER_MINUTE", str(voyage[0]))
    monkeypatch.setenv("VOYAGE_TOKENS_PER_MINUTE", str(voyage[1]))
    reranker = VoyageReranker.from_settings(Settings(_env_file=None))

    limiter = reranker._limiter
    assert (limiter.requests_per_minute, limiter.tokens_per_minute) == expected
    reranker.close()
