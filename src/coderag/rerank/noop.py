"""A reranker that changes nothing (S13): the order it is given is the order it returns.

It stands where a real reranker would, so the code that reranks has one path whether the rerank
is on or off, and a test can tell that a reranker is in the way by its model name, `noop`.
"""

from collections.abc import Sequence

from coderag.rerank.base import Reranked, RerankStats


class NoopReranker:
    def __init__(self) -> None:
        self._stats = RerankStats()

    @property
    def model(self) -> str:
        return "noop"

    @property
    def stats(self) -> RerankStats:
        return self._stats

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        count = len(documents)
        self._stats.calls += 1
        self._stats.documents += count
        # Strictly falling scores: the first document is the best.
        return Reranked(scores=tuple(float(count - position) for position in range(count)))
