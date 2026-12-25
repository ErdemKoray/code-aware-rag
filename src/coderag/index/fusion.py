"""Reciprocal rank fusion of the dense and the sparse channel (S12).

The two channels score on scales that cannot be added (dense cosine 0.5 to 0.8, sparse BM25 15 to
40), so only their *order* is used. A chunk that a channel put at rank r (1 is the best) gets

    weight_of_the_channel / (k + r)

from that channel, and the scores of the channels are added. A chunk that only one channel
found gets only that channel's share. `k` flattens the curve: the larger it is, the less the top
ranks outweigh the lower ones. The score of a test chunk is multiplied by `test_weight` (1 leaves
it alone, below 1 sends test chunks down); see decision L5 for why the path tokens of the sparse
text make that worth having.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from coderag.config import Settings
from coderag.index.store import ChunkStore, Hit

SCORE_DIGITS = 12  # fused scores equal to this many decimals are a tie


@dataclass(frozen=True, slots=True)
class FusionParams:
    k: int = 60
    dense_weight: float = 1.0
    sparse_weight: float = 1.0
    test_weight: float = 1.0  # multiplies the score of a chunk of a test file
    depth: int = 50  # how many results each channel is asked for

    @classmethod
    def from_settings(cls, settings: Settings) -> "FusionParams":
        return cls(
            k=settings.rrf_k,
            dense_weight=settings.rrf_dense_weight,
            sparse_weight=settings.rrf_sparse_weight,
            test_weight=settings.rrf_test_weight,
            depth=settings.rrf_depth,
        )

    def __post_init__(self) -> None:
        if self.k < 0 or self.depth < 1:
            raise ValueError("k must not be negative and depth must be at least 1")
        if min(self.dense_weight, self.sparse_weight, self.test_weight) < 0:
            raise ValueError("weights must not be negative")


@dataclass(frozen=True, slots=True)
class FusedHit:
    """A chunk with the score of the fusion and what each channel said about it."""

    hit: Hit  # its `score` is the fused one
    dense_rank: int | None  # 1-based; None when the dense channel did not return it
    sparse_rank: int | None
    dense_score: float | None
    sparse_score: float | None

    @property
    def score(self) -> float:
        return self.hit.score


def _fused_key(fused: FusedHit) -> tuple[float, str, int, str]:
    hit = fused.hit
    return (-round(hit.score, SCORE_DIGITS), hit.path, hit.start_line, hit.chunk_id)


def fuse(
    dense: Sequence[Hit], sparse: Sequence[Hit], params: FusionParams | None = None
) -> list[FusedHit]:
    """The union of the two rankings, best first; equal scores by path, line and chunk id.

    A chunk whose score is 0 (every channel that found it has weight 0, or it is a test chunk and
    `test_weight` is 0) is left out."""
    params = params or FusionParams()
    chunks: dict[str, Hit] = {}
    ranks: dict[str, list[int | None]] = {}
    scores: dict[str, list[float | None]] = {}
    for channel, hits in enumerate((dense, sparse)):
        for rank, hit in enumerate(hits, start=1):
            chunks.setdefault(hit.chunk_id, hit)
            ranks.setdefault(hit.chunk_id, [None, None])[channel] = rank
            scores.setdefault(hit.chunk_id, [None, None])[channel] = hit.score
    weights = (params.dense_weight, params.sparse_weight)
    fused = []
    for chunk_id, hit in chunks.items():
        total = sum(
            weight / (params.k + rank)
            for weight, rank in zip(weights, ranks[chunk_id], strict=True)
            if rank is not None
        )
        if hit.is_test:
            total *= params.test_weight
        if total <= 0:
            continue  # a channel (or test chunks) with weight 0 is not asked at all
        fused.append(
            FusedHit(
                hit=replace(hit, score=total),
                dense_rank=ranks[chunk_id][0],
                sparse_rank=ranks[chunk_id][1],
                dense_score=scores[chunk_id][0],
                sparse_score=scores[chunk_id][1],
            )
        )
    return sorted(fused, key=_fused_key)


def hybrid_search(
    store: ChunkStore,
    vector: Sequence[float],
    query: str,
    limit: int = 10,
    params: FusionParams | None = None,
    kinds: Sequence[str] = (),
    include_tests: bool = True,
) -> list[FusedHit]:
    """Ask both channels for their best `params.depth` chunks and fuse them."""
    params = params or FusionParams()
    depth = max(params.depth, limit)
    dense = store.search(vector, limit=depth, kinds=kinds, include_tests=include_tests)
    sparse = store.search_sparse(query, limit=depth, kinds=kinds, include_tests=include_tests)
    return fuse(dense, sparse, params)[:limit]
