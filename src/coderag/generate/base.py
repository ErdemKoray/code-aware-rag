"""The generator interface (decision G1): what the rest of the program needs from a language model.

A generator gets the fixed instructions, the context and the question, and returns the text it
wrote with what the call cost in tokens. The text may be streamed to `on_text` as it arrives.
Everything that is not the model itself (the prompt, the cache, the citation check, the cost) is
outside of it, so the tests use `FakeGenerator` and never touch the network.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class GenerationError(Exception):
    """A generation call failed for good (a message without secrets)."""


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    system: str  # the fixed instructions
    context: str  # the packed context, as it is sent
    question: str
    max_tokens: int
    effort: str  # how hard the model thinks: low, medium, high ...


@dataclass(frozen=True, slots=True)
class Usage:
    """What a call used, as the service counts it (a fake estimates)."""

    input_tokens: int = 0  # not read from and not written to the prompt cache
    output_tokens: int = 0
    cache_write_tokens: int = 0  # prompt tokens written to the prompt cache (5 minutes)
    cache_read_tokens: int = 0  # prompt tokens read from the prompt cache

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
        )


@dataclass(frozen=True, slots=True)
class Generation:
    text: str
    model: str
    usage: Usage
    stop_reason: str  # "end_turn", "max_tokens", "refusal" ...
    seconds: float = 0.0
    request_id: str | None = None


OnText = Callable[[str], None]


@runtime_checkable
class Generator(Protocol):
    @property
    def model(self) -> str: ...

    def generate(self, request: GenerationRequest, on_text: OnText | None = None) -> Generation:
        """Write the answer; pieces of the text go to `on_text` while it is written."""
        ...
