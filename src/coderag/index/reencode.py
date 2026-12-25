"""Make the sparse vectors of a collection again, in place, without touching the dense ones (J1).

The sparse vector of a chunk is a function of its text and of the average document length of the
collection (`index.sparse`). When either changes (another tokenizer, another text for the sparse
side, a corpus that has drifted) the stored sparse vectors are out of date, and nothing needs the
embedding service to fix that: the dense vectors and the payloads stay as they are, and the sparse
ones are made again on this machine.

Like the copy of sprint 09 this refuses a collection that is not exactly the chunks of the
repository, made from the same texts (`migrate.check_source`), and it checks its own work: the
dense vectors and the payloads of every point must be bit for bit what they were, and every
sparse vector must be the one its chunk's text gives.
"""

import hashlib
import json
import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from coderag.chunking.model import Chunk
from coderag.index.migrate import check_source, texts_by_point
from coderag.index.sparse import SparseEncoder, average_length, document_text
from coderag.index.store import SPARSE_NAME, VECTOR_NAME, ChunkStore

BATCH = 256


@dataclass(slots=True)
class Reencoding:
    """What `reencode_sparse` did and found."""

    points: int = 0
    average_length_before: float = 0.0
    average_length_after: float = 0.0
    dense_unchanged: bool = False
    sparse_changed: int = 0  # points whose sparse vector is not what it was
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def fingerprint(store: ChunkStore) -> str:
    """One hash of every point's id, payload and dense vector (the sparse vector is left out)."""
    digest = hashlib.sha256()
    for record in sorted(store.records(with_vectors=True), key=lambda r: str(r.id)):
        digest.update(str(record.id).encode())
        digest.update(json.dumps(record.payload, sort_keys=True).encode())
        vector = record.vector[VECTOR_NAME]
        digest.update(struct.pack(f"{len(vector)}f", *vector))
    return digest.hexdigest()


def _sparse_of(store: ChunkStore) -> dict[str, tuple[tuple[int, ...], tuple[float, ...]]]:
    return {
        str(r.id): (tuple(r.vector[SPARSE_NAME].indices), tuple(r.vector[SPARSE_NAME].values))
        for r in store.records(with_vectors=True)
    }


def reencode_sparse(
    store: ChunkStore,
    chunks: Sequence[Chunk],
    on_progress: Callable[[int, int], None] | None = None,
) -> Reencoding:
    """Make every sparse vector of `store` again from `chunks` and check that nothing else moved.

    Raises `MigrationError` (nothing is changed) when the collection is not these chunks.
    """
    check_source(store, chunks)
    texts = texts_by_point(chunks)
    result = Reencoding(points=len(texts), average_length_before=store.encoder.average_length)
    dense_before = fingerprint(store)
    sparse_before = _sparse_of(store)

    store.set_average_length(average_length(texts.values()))
    ids = list(texts)
    for start in range(0, len(ids), BATCH):
        group = ids[start : start + BATCH]
        store.replace_sparse(group, [texts[pid] for pid in group])
        if on_progress is not None:
            on_progress(min(start + BATCH, len(ids)), len(ids))

    result.average_length_after = store.encoder.average_length
    result.dense_unchanged = fingerprint(store) == dense_before
    if not result.dense_unchanged:
        result.problems.append("the dense vectors or the payloads changed")
    if store.count() != len(texts):
        result.problems.append(f"{store.count()} points after, {len(texts)} chunks")

    encoder = SparseEncoder(result.average_length_after)
    after = _sparse_of(store)
    for pid, text in texts.items():
        expected = encoder.document(document_text(text))
        found = after.get(pid)
        if (
            found is None
            or found[0] != expected.indices
            or any(abs(a - b) > 1e-6 for a, b in zip(found[1], expected.values, strict=True))
        ):
            result.problems.append(f"{pid}: the sparse vector is not the one of the chunk's text")
        elif found != sparse_before.get(pid):
            result.sparse_changed += 1
    return result
