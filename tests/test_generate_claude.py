from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from coderag.generate.base import GenerationError, GenerationRequest, Generator, Usage
from coderag.generate.claude import AnthropicGenerator

KEY = "sk-ant-test-0123456789"
REQUEST = GenerationRequest("the rules", "### a.py:1-2\n 1| x", "How?", 321, "low")


class Stream:
    def __init__(self, pieces, final):
        self.text_stream = iter(pieces)
        self._final = final

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._final


def message(text="STATUS: ANSWERED\nok", **usage):
    fields = {
        "input_tokens": 11,
        "output_tokens": 22,
        "cache_creation_input_tokens": 33,
        "cache_read_input_tokens": 44,
    } | usage
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(**fields),
        model="claude-haiku-5-5",
        stop_reason="end_turn",
        _request_id="req_1",
    )


class Client:
    """Stands in for anthropic.Anthropic: nothing here can reach a network."""

    def __init__(self, pieces=("STATUS: ANSWERED\n", "ok"), final=None, error=None):
        self.calls: list[dict] = []
        self._pieces, self._final, self._error = pieces, final or message(), error
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **arguments):
        self.calls.append(arguments)
        if self._error is not None:
            raise self._error
        return Stream(self._pieces, self._final)


def generator(client: Client) -> AnthropicGenerator:
    return AnthropicGenerator(KEY, "claude-haiku-5-5", client=client)  # type: ignore[arg-type]


def test_the_request_is_rules_context_question_in_order_with_two_cache_breakpoints():
    client = Client()

    generator(client).generate(REQUEST)

    (call,) = client.calls
    assert call["model"] == "claude-haiku-5-5" and call["max_tokens"] == 321
    assert call["output_config"] == {"effort": "low"}
    (system,) = call["system"]
    assert system["text"] == "the rules" and system["cache_control"] == {"type": "ephemeral"}
    (user,) = call["messages"]
    context, question = user["content"]
    assert context["text"] == "<context>\n### a.py:1-2\n 1| x\n</context>"
    assert context["cache_control"] == {"type": "ephemeral"}
    assert question["text"] == "Question: How?" and "cache_control" not in question
    assert "temperature" not in call and "thinking" not in call and "stream" not in call


def test_the_text_is_streamed_and_the_usage_is_the_one_the_service_counted():
    client, shown = Client(), []

    result = generator(client).generate(REQUEST, shown.append)

    assert shown == ["STATUS: ANSWERED\n", "ok"]
    assert result.text == "STATUS: ANSWERED\nok"  # the thinking block is not text
    assert result.usage == Usage(11, 22, 33, 44) and result.stop_reason == "end_turn"
    assert result.model == "claude-haiku-5-5" and result.request_id == "req_1"
    assert result.seconds >= 0


def test_a_usage_without_cache_fields_counts_zero():
    final = message(cache_creation_input_tokens=None, cache_read_input_tokens=None)

    result = generator(Client(final=final)).generate(REQUEST)

    assert result.usage == Usage(11, 22, 0, 0)


def test_it_is_a_generator_and_makes_no_request_when_it_is_made():
    made = AnthropicGenerator(KEY, "claude-haiku-5-5")

    assert isinstance(made, Generator) and made.model == "claude-haiku-5-5"


def response(status: int) -> httpx2.Response:
    return httpx2.Response(
        status, request=httpx2.Request("POST", "https://api.invalid/v1/messages")
    )


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (
            anthropic.AuthenticationError("bad", response=response(401), body=None),
            "key was refused",
        ),
        (anthropic.PermissionDeniedError("no", response=response(403), body=None), "may not use"),
        (anthropic.NotFoundError("gone", response=response(404), body=None), "was not found"),
        (anthropic.RateLimitError("slow", response=response(429), body=None), "rate limited"),
        (anthropic.InternalServerError("oops", response=response(500), body=None), "answered 500"),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.invalid")),
            "could not reach",
        ),
    ],
)
def test_a_failure_becomes_a_one_line_error_without_the_key(error, words):
    with pytest.raises(GenerationError) as caught:
        generator(Client(error=error)).generate(REQUEST)

    assert words in str(caught.value) and KEY not in str(caught.value)
    assert "\n" not in str(caught.value)


def test_a_key_in_what_the_service_says_is_cut_out():
    error = anthropic.BadRequestError(f"bad key {KEY} given", response=response(400), body=None)

    with pytest.raises(GenerationError) as caught:
        generator(Client(error=error)).generate(REQUEST)

    assert "***" in str(caught.value) and KEY not in str(caught.value)


def test_the_key_comes_from_the_settings_and_a_missing_one_is_named_not_shown(monkeypatch):
    from coderag.config import MissingSettingError, Settings

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(MissingSettingError, match="ANTHROPIC_API_KEY is not set"):
        AnthropicGenerator.from_settings(Settings(_env_file=None), "claude-haiku-5-5")

    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    made = AnthropicGenerator.from_settings(Settings(_env_file=None), "claude-sonnet-5-6")
    assert made.model == "claude-sonnet-5-6"


def test_a_model_without_a_price_is_refused_because_it_could_not_be_limited(monkeypatch):
    from coderag.config import MissingSettingError, Settings

    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)

    with pytest.raises(MissingSettingError, match="no list price is known"):
        AnthropicGenerator.from_settings(Settings(_env_file=None), "claude-unheard-of")


def test_a_test_cannot_reach_the_api_even_with_a_real_client_and_a_key():
    real = AnthropicGenerator(KEY, "claude-haiku-5-5")  # the real SDK client, no stub

    with pytest.raises(GenerationError, match="could not reach"):
        real.generate(REQUEST)
