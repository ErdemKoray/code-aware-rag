"""Put the candidates of the hybrid search in the order of a reranker (S13).

The reranker scores every candidate; the candidates are sorted by that score, best first. A tie
(the service gives coarse scores, so ties happen) keeps the order the hybrid search gave, which
is also what makes the result the same every time.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from coderag.index.store import Hit
from coderag.rerank.base import Reranked, Reranker, RerankError
from coderag.rerank.documents import DocumentOf


@dataclass(frozen=True, slots=True)
class RerankedHit:
    hit: Hit  # its `score` is the reranker's
    before_rank: int  # 1-based place in the list the reranker was given
    before_score: float  # the score that list had given it (the fused score)

    @property
    def score(self) -> float:
        return self.hit.score


def rerank_hits(
    reranker: Reranker,
    query: str,
    hits: Sequence[Hit],
    document_of: DocumentOf,
    limit: int | None = None,
) -> tuple[list[RerankedHit], Reranked]:
    """The hits sorted by the reranker's score (cut to `limit`), and what the call cost."""
    if not hits:
        return [], Reranked(scores=())
    result = reranker.rerank(query, [document_of(hit) for hit in hits])
    if len(result.scores) != len(hits):
        raise RerankError(f"{len(result.scores)} scores for {len(hits)} candidates")
    order = sorted(range(len(hits)), key=lambda i: (-result.scores[i], i))
    ranked = [
        RerankedHit(
            hit=replace(hits[i], score=result.scores[i]),
            before_rank=i + 1,
            before_score=hits[i].score,
        )
        for i in order
    ]
    return (ranked if limit is None else ranked[:limit]), result
