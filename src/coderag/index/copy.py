"""Copy a collection from one Qdrant to another as it is, and check the copy (S22).

This is how the local index becomes the index of a server: the points are read with both their
vectors and their payload and written unchanged, so nothing is embedded and no weight is made
again. `verify_index` then compares the two collections: the same points with the same payload, the
same vectors in a sample of them, and the same answers to searches in both channels.
"""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from qdrant_client import QdrantClient, models

from coderag.index.store import SPARSE_NAME, VECTOR_NAME, ChunkStore

BATCH = 256
# A server normalises a cosine vector again when it takes it; this is rounding.
TOLERANCE = 1e-6


class CopyError(Exception):
    """The collection cannot be copied."""


@dataclass(slots=True)
class Verification:
    source_points: int = 0
    target_points: int = 0
    sampled: int = 0  # points whose vectors were compared
    max_dense_difference: float = 0.0
    searches: int = 0  # points both collections were asked about, by vector and by words
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def open_collection(client: QdrantClient, collection: str) -> ChunkStore:
    """The store of an existing dense + sparse collection, with the size and model it holds."""
    if not client.collection_exists(collection):
        raise CopyError(f"there is no collection {collection!r}")
    vectors = client.get_collection(collection).config.params.vectors
    dense = vectors.get(VECTOR_NAME) if isinstance(vectors, dict) else None
    if dense is None:
        raise CopyError(f"collection {collection!r} has no dense vector")
    first = next(iter(ChunkStore.reader(client, collection).records(batch=1)), None)
    model = (first.payload or {}).get("embedding_model") if first else None
    if not model:
        raise CopyError(f"collection {collection!r} is empty")
    return ChunkStore(client, collection, dense.size, model)


def copy_index(
    source: ChunkStore,
    target: ChunkStore,
    recreate: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> int:
    """Write every point of `source` into `target` as it is; the number written.

    The target collection is made here with the source's average document length (its sparse
    weights depend on it). An existing one is written over, point by point, unless `recreate`
    drops it first; points it has beyond the source's stay, and `verify_index` reports them.
    """
    average = source.encoder.average_length
    target.ensure(recreate=recreate, average_length=average)
    if target.encoder.average_length != average:
        raise CopyError(
            f"collection {target.collection!r} holds sparse weights made with another average "
            "length; make it again with --recreate"
        )
    total, done = source.count(), 0
    batch: list[models.Record] = []

    def write() -> None:
        nonlocal done
        target.put_records(batch)
        done += len(batch)
        batch.clear()
        if on_progress is not None:
            on_progress(done, total)

    for record in source.records(with_vectors=True, batch=BATCH):
        batch.append(record)
        if len(batch) == BATCH:
            write()
    if batch:
        write()
    return done


def _payloads(store: ChunkStore) -> dict[str, dict]:
    return {str(record.id): record.payload or {} for record in store.records()}


def verify_index(
    source: ChunkStore,
    target: ChunkStore,
    samples: int = 500,
    searches: int = 20,
    seed: int = 0,
) -> Verification:
    """Test that `target` holds what `source` holds.

    The same points with the same payload (all of them), the same two vectors (a random sample of
    `samples`), and for `searches` points of the sample the same ten chunks for the point's own
    dense vector and for the words of its name, in the order the program ranks them.
    """
    result = Verification(source_points=source.count(), target_points=target.count())
    if source.encoder.average_length != target.encoder.average_length:
        result.problems.append("the average document length of the sparse weights differs")
    old, new = _payloads(source), _payloads(target)
    if old.keys() != new.keys():
        result.problems.append(
            f"the points differ: {len(old.keys() - new.keys())} are missing from the copy, "
            f"{len(new.keys() - old.keys())} are only in it"
        )
        return result
    different = sum(1 for point in old if old[point] != new[point])
    if different:
        result.problems.append(f"{different} payloads differ")

    ids = sorted(old)
    chosen = random.Random(seed).sample(ids, min(samples, len(ids)))
    result.sampled = len(chosen)
    for start in range(0, len(chosen), BATCH):
        _compare_vectors(source, target, chosen[start : start + BATCH], result)

    asked = source.retrieve(chosen[:searches])
    result.searches = len(asked)
    for record in asked:
        payload = record.payload or {}
        vector = record.vector[VECTOR_NAME]
        words = f"{payload.get('qualified_name') or ''} {payload.get('file_path') or ''}"
        for channel, found, copied in (
            ("dense", source.search(vector), target.search(vector)),
            ("sparse", source.search_sparse(words), target.search_sparse(words)),
        ):
            if [hit.chunk_id for hit in found] != [hit.chunk_id for hit in copied]:
                result.problems.append(f"{record.id}: the {channel} search differs")
    return result


def _compare_vectors(
    source: ChunkStore, target: ChunkStore, ids: Sequence[str], result: Verification
) -> None:
    old = {str(record.id): record.vector for record in source.retrieve(ids)}
    new = {str(record.id): record.vector for record in target.retrieve(ids)}
    for point in ids:
        a, b = old[point][VECTOR_NAME], new[point][VECTOR_NAME]
        difference = max((abs(x - y) for x, y in zip(a, b, strict=False)), default=0.0)
        result.max_dense_difference = max(result.max_dense_difference, difference)
        if len(a) != len(b) or difference > TOLERANCE:
            result.problems.append(f"{point}: the dense vector differs by {difference:.2e}")
        sparse, copied = old[point][SPARSE_NAME], new[point][SPARSE_NAME]
        # A server may give the terms of a sparse vector back in another order.
        x = dict(zip(sparse.indices, sparse.values, strict=True))
        y = dict(zip(copied.indices, copied.values, strict=True))
        if x.keys() != y.keys() or any(abs(x[term] - y[term]) > TOLERANCE for term in x):
            result.problems.append(f"{point}: the sparse vector differs")
