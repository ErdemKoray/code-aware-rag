"""Chunks into the vector store, incrementally and resumably (decisions G8, J4 to J6).

What the index holds is compared with what the chunks say now, through the manifest
(`index.manifest`, `index.plan`):

- a chunk the index does not hold, or holds from another text, is embedded and stored;
- a chunk that only moved to other lines keeps its vector and gets a new payload;
- a chunk that is no longer wanted loses its point (and its row).

So a second run over the same repository embeds nothing, and an edit costs the chunks it touches.
The embedded chunks are stored in groups, each followed by its rows in the manifest, so an
interruption (an error, a rate limit, Ctrl+C) loses at most the group in flight and the next run
continues where this one stopped.

The vector index is the truth and the manifest is written after it. Before a run the two are made
to agree (`reconcile`): a row whose point is gone is dropped, and a point without a row (a crash
between the two writes, an index made before the manifest existed) is taken in from its payload.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coderag.chunking.model import Chunk
from coderag.embed.base import Embedder
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile
from coderag.index.manifest import Entry, Manifest, entry_of
from coderag.index.plan import Plan, make_plan
from coderag.index.sparse import average_length
from coderag.index.store import ChunkStore, embed_hash_of, point_id, text_hash

GROUP_SIZE = 64  # texts embedded, then stored, together


@dataclass(frozen=True, slots=True)
class IndexResult:
    chunks: int  # wanted
    already_done: int  # stored from an earlier run, not embedded again (unchanged and moved)
    embedded: int  # embedded by this run (added and updated)
    deleted: int  # points removed because no chunk wants them
    tokens: int  # as counted by the embedder during this run
    requests: int
    elapsed_seconds: float
    stored: int  # points in the collection at the end
    added: int = 0
    updated: int = 0
    moved: int = 0
    unchanged: int = 0
    files_added: int = 0
    files_changed: int = 0
    files_deleted: int = 0
    average_length_stored: float = 0.0  # what the sparse weights of the collection use
    average_length_now: float = 0.0  # what the chunks of the repository have today


def select_chunks(files: Sequence[SourceFile], include_tests: bool = True) -> list[Chunk]:
    """The chunks to index, in file order; test files are left out unless `include_tests`."""
    return [chunk for file in files if include_tests or not file.is_test for chunk in file.chunks]


def embedding_texts(chunks: Sequence[Chunk]) -> dict[str, str]:
    return {chunk.id: embedding_text(chunk) for chunk in chunks}


# --- making the manifest agree with the index --------------------------------------------------


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """How the manifest differs from the index, and the rows it should have."""

    entries: Mapping[str, Entry]  # chunk id -> row, as the index says
    drop: tuple[str, ...]  # rows whose point is gone
    adopt: tuple[Entry, ...]  # points without a row (or whose row disagrees with the payload)
    embed_hashes: Mapping[str, str]  # point id -> embed_hash to write into old payloads


def _entry_from_payload(payload: Mapping[str, Any], embed_hash: str) -> Entry:
    return Entry(
        chunk_id=payload["chunk_id"],
        point_id=point_id(payload["chunk_id"]),
        path=payload["file_path"],
        qualname=payload["qualified_name"],
        kind=payload["kind"],
        part=payload.get("part", 1),
        content_hash=text_hash(payload.get("text", "")),
        embed_hash=embed_hash,
        text_hash=payload.get("text_hash", ""),
        start_line=payload["start_line"],
        end_line=payload["end_line"],
        is_test=bool(payload["is_test"]),
    )


def reconcile(
    store: ChunkStore | None,
    manifest: Manifest,
    chunks: Sequence[Chunk],
    texts: Mapping[str, str],
) -> Reconciliation:
    """Compare the manifest with the points of the index. Nothing is changed.

    `store` is None when there is no collection yet: then the manifest stands as it is.
    """
    stored = manifest.entries()
    if store is None:
        return Reconciliation(stored, (), (), {})
    points = store.payloads()
    current = {point_id(chunk.id): chunk for chunk in chunks}
    by_point = {entry.point_id: entry for entry in stored.values()}

    drop = tuple(entry.chunk_id for entry in stored.values() if entry.point_id not in points)
    entries = {cid: e for cid, e in stored.items() if e.point_id in points}
    adopt: list[Entry] = []
    embed_hashes: dict[str, str] = {}
    for pid, payload in points.items():
        row = by_point.get(pid)
        embed_hash = payload.get("embed_hash")
        if row is not None and (embed_hash is None or embed_hash == row.embed_hash):
            continue
        if embed_hash is None:
            # A point from before the manifest: its vector was made from `text_hash`'s text. When
            # that is the text of its chunk today, the vector is current; otherwise it is not.
            chunk = current.get(pid)
            if chunk is not None and payload.get("text_hash") == text_hash(texts[chunk.id]):
                embed_hash = embed_hash_of(texts[chunk.id])
                embed_hashes[pid] = embed_hash
            else:
                embed_hash = ""  # unknown: the plan will embed it again
        entry = _entry_from_payload(payload, embed_hash)
        adopt.append(entry)
        entries[entry.chunk_id] = entry
    return Reconciliation(entries, drop, tuple(adopt), embed_hashes)


def plan_index(
    chunks: Sequence[Chunk], store: ChunkStore | None, manifest: Manifest
) -> tuple[Plan, Reconciliation]:
    """The plan for a run, from what the index and the manifest hold; nothing is changed."""
    texts = embedding_texts(chunks)
    reconciled = reconcile(store, manifest, chunks, texts)
    return make_plan(chunks, texts, reconciled.entries), reconciled


# --- the run -----------------------------------------------------------------------------------


def index_chunks(
    chunks: Sequence[Chunk],
    embedder: Embedder,
    store: ChunkStore,
    manifest: Manifest | None = None,
    group_size: int = GROUP_SIZE,
    on_progress: Callable[[int, int], None] | None = None,
) -> IndexResult:
    """Make the collection hold `chunks`, embedding only what it does not hold yet.

    `on_progress(done, total)` is called after each stored group, `done` counting the chunks that
    were already there. The collection must exist (`store.ensure()`). Without a `manifest` one
    that is not kept is used: the run then starts from what the points say.
    """
    started = time.monotonic()
    before = (embedder.stats.tokens, embedder.stats.requests)
    if manifest is None:
        manifest = Manifest.open(":memory:", store.collection, embedder.model, embedder.dim)
    texts = embedding_texts(chunks)
    plan, reconciled = plan_index(chunks, store, manifest)

    # What the manifest missed or got wrong first, then the work.
    manifest.remove(reconciled.drop)
    manifest.put(reconciled.adopt)
    store.set_embed_hashes(dict(reconciled.embed_hashes))

    stale_rows = manifest.entries()
    store.delete([stale_rows[chunk_id].point_id for chunk_id in plan.stale])
    manifest.remove(plan.stale)

    store.update_payloads(plan.moved, [texts[c.id] for c in plan.moved])
    manifest.put(plan.entries[c.id] for c in plan.moved)

    done = len(chunks) - len(plan.embed)
    if on_progress is not None:
        on_progress(done, len(chunks))
    for start in range(0, len(plan.embed), group_size):
        group = plan.embed[start : start + group_size]
        group_texts = [texts[c.id] for c in group]
        store.upsert(group, group_texts, embedder.embed_documents(group_texts))
        manifest.put(plan.entries[c.id] for c in group)
        done += len(group)
        if on_progress is not None:
            on_progress(done, len(chunks))

    return IndexResult(
        chunks=len(chunks),
        already_done=plan.unchanged + len(plan.moved),
        embedded=len(plan.embed),
        deleted=len(plan.stale),
        tokens=embedder.stats.tokens - before[0],
        requests=embedder.stats.requests - before[1],
        elapsed_seconds=time.monotonic() - started,
        stored=store.count(),
        added=plan.added,
        updated=plan.updated,
        moved=len(plan.moved),
        unchanged=plan.unchanged,
        files_added=plan.files_added,
        files_changed=plan.files_changed,
        files_deleted=plan.files_deleted,
        average_length_stored=store.encoder.average_length,
        average_length_now=average_length(texts.values()),
    )


__all__ = [
    "GROUP_SIZE",
    "IndexResult",
    "Reconciliation",
    "embedding_texts",
    "entry_of",
    "index_chunks",
    "plan_index",
    "reconcile",
    "select_chunks",
]
