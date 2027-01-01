"""The Anthropic generator: Claude through the official SDK, streamed (decisions G2, G6).

The request is `system` (the fixed instructions) and one user message of two blocks, the
context and then the question. The system block and the context block each end with a cache
breakpoint, so a second request that shares the instructions (or the instructions and the
context) reads them from the prompt cache; the question, which changes most, comes last. The
text is streamed to the caller as it arrives and the usage of the final message is returned.

The key comes from the settings and goes only to the SDK client; it is never logged, printed
or put in an error message (`redact` cuts it out of whatever the service says).
"""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import anthropic

from coderag.config import MissingSettingError, Settings, require
from coderag.generate.base import (
    Generation,
    GenerationError,
    GenerationRequest,
    OnText,
    Usage,
)
from coderag.generate.pricing import PRICES
from coderag.generate.prompt import context_message, question_message

CACHE = {"type": "ephemeral"}  # the 5-minute prompt cache


@contextmanager
def service_errors(model: str, redact: Callable[[str], str]) -> Iterator[None]:
    """What can go wrong at the service, as a `GenerationError` that holds no secret."""
    try:
        yield
    except anthropic.AuthenticationError:
        raise GenerationError("the Anthropic API key was refused") from None
    except anthropic.PermissionDeniedError:
        raise GenerationError("the Anthropic API key may not use this model") from None
    except anthropic.NotFoundError:
        raise GenerationError(f"the model {model!r} was not found") from None
    except anthropic.BadRequestError as error:
        raise GenerationError(f"the request was refused: {redact(error.message)}") from None
    except anthropic.RateLimitError:
        raise GenerationError("still rate limited by the Anthropic API after retries") from None
    except anthropic.APIStatusError as error:
        raise GenerationError(
            f"the Anthropic API answered {error.status_code}: {redact(error.message)}"
        ) from None
    except anthropic.APIConnectionError:
        raise GenerationError("could not reach the Anthropic API") from None


def usage_of(message: Any) -> Usage:
    usage = message.usage
    return Usage(
        input_tokens=usage.input_tokens or 0,
        output_tokens=usage.output_tokens or 0,
        cache_write_tokens=usage.cache_creation_input_tokens or 0,
        cache_read_tokens=usage.cache_read_input_tokens or 0,
    )


class AnthropicGenerator:
    def __init__(
        self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None
    ) -> None:
        self._key = api_key
        self._model = model
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=2, timeout=120.0)

    @classmethod
    def from_settings(cls, settings: Settings, model: str) -> "AnthropicGenerator":
        if model not in PRICES:  # its cost could not be held against the spend limits
            raise MissingSettingError(
                f"no list price is known for the model {model!r}; add it to "
                "coderag/generate/pricing.py before using it"
            )
        return cls(require(settings.anthropic_api_key, "ANTHROPIC_API_KEY"), model)

    @property
    def model(self) -> str:
        return self._model

    def redact(self, text: str) -> str:
        return text.replace(self._key, "***") if self._key else text

    def _arguments(self, request: GenerationRequest) -> dict:
        return {
            "model": self._model,
            "max_tokens": request.max_tokens,
            "system": [{"type": "text", "text": request.system, "cache_control": CACHE}],
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": context_message(request.context),
                            "cache_control": CACHE,
                        },
                        {"type": "text", "text": question_message(request.question)},
                    ],
                }
            ],
            "output_config": {"effort": request.effort},
        }

    def generate(self, request: GenerationRequest, on_text: OnText | None = None) -> Generation:
        started = time.monotonic()
        with service_errors(self._model, self.redact):
            with self._client.messages.stream(**self._arguments(request)) as stream:
                for piece in stream.text_stream:
                    if on_text is not None:
                        on_text(piece)
                final = stream.get_final_message()
        text = "".join(block.text for block in final.content if block.type == "text")
        return Generation(
            text=text,
            model=final.model or self._model,
            usage=usage_of(final),
            stop_reason=str(final.stop_reason),
            seconds=time.monotonic() - started,
            request_id=getattr(final, "_request_id", None),
        )
