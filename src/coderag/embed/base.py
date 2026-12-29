"""The embedder interface (decision E4): what the rest of the program needs from an embedding model.

Documents and queries are embedded apart, because retrieval models treat them differently: the
same text gives two different vectors. `dim` and `model` are known without a call, so a vector
store can be created before anything is embedded.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class EmbeddingError(Exception):
    """An embedding call failed (a message without secrets). `transient` says that the cause may
    pass (no answer, a 429 or a 5xx that outlasted the tries), so the work is worth another go
    later; everything else (a bad key, a refused request) is not."""

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


@dataclass
class EmbedStats:
    """What an embedder has done since it was made."""

    calls: int = 0  # embed_documents and embed_query calls
    requests: int = 0  # batches sent (HTTP requests for a remote model)
    texts: int = 0
    tokens: int = 0  # as counted by the model, or estimated for a fake
    retries: int = 0  # requests sent again after a failure


@dataclass
class TokenTally:
    """The embedding tokens used while one request was served."""

    tokens: int = 0


# Per thread (and per asyncio task): the stats of an embedder are shared by every request.
_TALLY: ContextVar[TokenTally | None] = ContextVar("embedding_tokens", default=None)


@contextmanager
def tally_tokens() -> Iterator[TokenTally]:
    """Count the tokens embedders use on this thread inside the block."""
    tally = TokenTally()
    before = _TALLY.set(tally)
    try:
        yield tally
    finally:
        _TALLY.reset(before)


def count_tokens(tokens: int) -> None:
    """An embedder says what a call used; it is added to the tally of the request, if any."""
    tally = _TALLY.get()
    if tally is not None:
        tally.tokens += tokens


@runtime_checkable
class Embedder(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def dim(self) -> int: ...

    @property
    def stats(self) -> EmbedStats: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector of `dim` numbers per text, in the order of the texts."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """The vector of one search question."""
        ...
