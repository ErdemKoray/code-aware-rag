"""Copy a dense-only collection into a dense + sparse one, without the embedding service (H7).

The index of sprint 08 holds a dense vector per chunk and nothing else; adding the sparse vector
means a new collection. Embedding all the chunks again would cost money and hours, and is not
needed: the dense vectors are read out of the old collection and written into the new one as they
are, and the sparse vectors are made on this machine from the text of the chunks.

Both halves are checked against the chunks of the repository. A point is copied only when the text
it was embedded from (its `text_hash`) is the text of the chunk now, so that the sparse vector is
made from the very text the dense vector was made from. `verify_copy` then tests the copy itself.
"""

import random
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field

from qdrant_client import QdrantClient, models

from coderag.chunking.model import Chunk
from coderag.embed.text import embedding_text
from coderag.index.sparse import SparseEncoder, average_length, document_text
from coderag.index.store import SPARSE_NAME, VECTOR_NAME, ChunkStore, point_id, text_hash

BATCH = 256
DENSE_TOLERANCE = 1e-6  # the new collection normalises the vectors again; this is rounding


class MigrationError(Exception):
    """The old collection does not match the chunks, so it cannot be copied."""


@dataclass(slots=True)
class Verification:
    """What `verify_copy` found."""

    source_points: int = 0
    target_points: int = 0
    sampled: int = 0
    max_dense_difference: float = 0.0
    searches: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def open_source(client: QdrantClient, collection: str) -> ChunkStore:
    """The store of an old dense-only collection, with the vector size and the model it holds."""
    if not client.collection_exists(collection):
        raise MigrationError(f"there is no collection {collection!r} to copy")
    vectors = client.get_collection(collection).config.params.vectors
    params = vectors.get(VECTOR_NAME) if isinstance(vectors, dict) else None
    if params is None:
        raise MigrationError(f"collection {collection!r} has no dense vector")
    first = next(iter(ChunkStore.reader(client, collection).records()), None)
    model = (first.payload or {}).get("embedding_model") if first else None
    if not model:
        raise MigrationError(f"collection {collection!r} is empty")
    return ChunkStore(client, collection, params.size, model)


def texts_by_point(chunks: Sequence[Chunk]) -> dict[str, str]:
    """Point id -> embedding text, for every chunk."""
    return {point_id(chunk.id): embedding_text(chunk) for chunk in chunks}


def check_source(source: ChunkStore, chunks: Sequence[Chunk]) -> None:
    """The old collection must hold exactly these chunks, made from the same texts."""
    texts = texts_by_point(chunks)
    stored = source.existing()
    missing = sum(1 for pid in texts if pid not in stored)
    extra = sum(1 for pid in stored if pid not in texts)
    changed = sum(
        1 for pid, found in stored.items() if pid in texts and found != text_hash(texts[pid])
    )
    if missing or extra or changed:
        raise MigrationError(
            f"collection {source.collection!r} does not match the chunks of the repository: "
            f"{missing} missing, {extra} not wanted, {changed} made from another text. "
            "Nothing was copied. Use the repository (and --no-tests) the index was made from."
        )


def migrate(
    source: ChunkStore,
    target: ChunkStore,
    chunks: Sequence[Chunk],
    recreate: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> int:
    """Copy every point of `source` into `target`, adding the sparse vector; the number copied.

    `source` must be the collection of exactly `chunks` (`check_source`). The target is made
    here, with the average length of the chunks; an existing one is kept (and added to) unless
    `recreate` is set. The embedding service is never asked for anything.
    """
    check_source(source, chunks)
    texts = texts_by_point(chunks)
    target.ensure(recreate=recreate, average_length=average_length(texts.values()))
    done = 0
    batch: list[models.Record] = []
    for record in source.records(with_vectors=True):
        batch.append(record)
        if len(batch) == BATCH:
            done += _copy(target, batch, texts)
            batch = []
            if on_progress is not None:
                on_progress(done, len(texts))
    if batch:
        done += _copy(target, batch, texts)
        if on_progress is not None:
            on_progress(done, len(texts))
    return done


def _copy(target: ChunkStore, records: Sequence[models.Record], texts: dict[str, str]) -> int:
    ids = [str(record.id) for record in records]
    target.put(
        ids,
        [dict(record.payload or {}) for record in records],
        [record.vector[VECTOR_NAME] for record in records],
        [texts[pid] for pid in ids],
    )
    return len(ids)


def _batches(ids: Sequence[str], size: int = 100) -> Iterator[Sequence[str]]:
    for start in range(0, len(ids), size):
        yield ids[start : start + size]


def verify_copy(
    source: ChunkStore,
    target: ChunkStore,
    chunks: Sequence[Chunk],
    samples: int = 500,
    searches: int = 20,
    seed: int = 0,
) -> Verification:
    """Test that `target` is a faithful copy of `source` with the right sparse vectors.

    The checks, in order:
    1. the two collections have the same number of points, the number of chunks;
    2. they have the same point ids;
    3. for `samples` points chosen at random (all of them if there are fewer): the payload is
       equal, the dense vector is equal (up to `DENSE_TOLERANCE`), and the sparse vector is the
       one the chunk's text gives;
    4. for `searches` of those points: asking both collections for the nearest chunks to the
       point's own dense vector gives the same ten chunks, the point itself first.
    """
    result = Verification(source_points=source.count(), target_points=target.count())
    texts = texts_by_point(chunks)
    if not result.source_points == result.target_points == len(texts):
        result.problems.append(
            f"point counts differ: source {result.source_points}, target "
            f"{result.target_points}, chunks {len(texts)}"
        )
    source_ids = sorted(str(r.id) for r in source.records())
    target_ids = sorted(str(r.id) for r in target.records())
    if source_ids != target_ids:
        result.problems.append(
            f"the point ids differ ({len(set(source_ids) ^ set(target_ids))} are in one only)"
        )
        return result

    chosen = random.Random(seed).sample(source_ids, min(samples, len(source_ids)))
    result.sampled = len(chosen)
    encoder = target.encoder
    for group in _batches(chosen):
        old = {str(r.id): r for r in source.retrieve(group)}
        new = {str(r.id): r for r in target.retrieve(group)}
        for pid in group:
            _compare_point(pid, old[pid], new[pid], texts[pid], encoder, result)

    queries = chosen[: min(searches, len(chosen))]
    result.searches = len(queries)
    for group in _batches(queries):
        for record in source.retrieve(group):
            vector = record.vector[VECTOR_NAME]
            old_hits = [h.chunk_id for h in source.search(vector, limit=10)]
            new_hits = [h.chunk_id for h in target.search(vector, limit=10)]
            if set(old_hits) != set(new_hits) or not new_hits:
                result.problems.append(f"{record.id}: the nearest chunks differ between the two")
            elif new_hits[0] != (record.payload or {}).get("chunk_id"):
                result.problems.append(f"{record.id}: the point is not its own nearest chunk")
    return result


def _compare_point(
    pid: str,
    old: models.Record,
    new: models.Record,
    text: str,
    encoder: SparseEncoder,
    result: Verification,
) -> None:
    if old.payload != new.payload:
        result.problems.append(f"{pid}: the payload differs")
    old_dense, new_dense = old.vector[VECTOR_NAME], new.vector[VECTOR_NAME]
    if len(old_dense) != len(new_dense):
        result.problems.append(f"{pid}: the dense vectors have different sizes")
    else:
        difference = max(
            (abs(a - b) for a, b in zip(old_dense, new_dense, strict=True)), default=0.0
        )
        result.max_dense_difference = max(result.max_dense_difference, difference)
        if difference > DENSE_TOLERANCE:
            result.problems.append(f"{pid}: the dense vector differs by {difference:.2e}")
    expected = encoder.document(document_text(text))
    stored = new.vector[SPARSE_NAME]
    if tuple(stored.indices) != expected.indices or any(
        abs(a - b) > 1e-6 for a, b in zip(stored.values, expected.values, strict=True)
    ):
        result.problems.append(f"{pid}: the sparse vector is not the one of the chunk's text")
