"""The embedder interface (decision E4): what the rest of the program needs from an embedding model.

Documents and queries are embedded apart, because retrieval models treat them differently: the
same text gives two different vectors. `dim` and `model` are known without a call, so a vector
store can be created before anything is embedded.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class EmbeddingError(Exception):
    """An embedding call failed for good (a message without secrets)."""


@dataclass
class EmbedStats:
    """What an embedder has done since it was made."""

    calls: int = 0  # embed_documents and embed_query calls
    requests: int = 0  # batches sent (HTTP requests for a remote model)
    texts: int = 0
    tokens: int = 0  # as counted by the model, or estimated for a fake
    retries: int = 0  # requests sent again after a failure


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
