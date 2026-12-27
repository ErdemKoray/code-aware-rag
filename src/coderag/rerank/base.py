"""The reranker interface (S13): what the rest of the program needs from a reranking model.

A reranker reads the question together with each candidate and says how well the candidate
answers it. It is slower and dearer than a vector search, so it only sees the few dozen
candidates that the hybrid search has found, and puts them in a better order.

`rerank` returns one score per document, in the order the documents were given (higher is
better), and what the call cost: the tokens the service counted, the seconds it took and whether
the answer came from the local cache (then the tokens and seconds are those of the call that
filled the cache).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class RerankError(Exception):
    """A rerank call failed for good (a message without secrets)."""


@dataclass
class RerankStats:
    """What a reranker has done since it was made."""

    calls: int = 0  # rerank() calls that reached the service (or the fake)
    requests: int = 0  # HTTP requests sent, retries not counted
    documents: int = 0
    tokens: int = 0  # as counted by the service
    retries: int = 0  # requests sent again after a failure


@dataclass(frozen=True, slots=True)
class Reranked:
    scores: tuple[float, ...]  # one per document, in the order given; higher is better
    tokens: int = 0
    seconds: float = 0.0
    from_cache: bool = False


@runtime_checkable
class Reranker(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def stats(self) -> RerankStats: ...

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        """A score for every document; the same number of scores as documents."""
        ...
