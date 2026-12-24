"""Chunks into the vector store, resumably (decision G8).

What is stored is compared with what the chunks say now: a chunk whose point exists and was made
from the same embedding text is done and is not sent to the embedder again; the rest is embedded in
groups and stored after each group, so an interruption (an error, a rate limit, Ctrl+C) loses at
most the group in flight. Points of chunks that are no longer wanted are removed, so that when the
run ends the collection holds exactly the chunks it was asked for.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from coderag.chunking.model import Chunk
from coderag.embed.base import Embedder
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile
from coderag.index.store import ChunkStore, point_id, text_hash

GROUP_SIZE = 64  # texts embedded, then stored, together


@dataclass(frozen=True, slots=True)
class IndexResult:
    chunks: int  # wanted
    already_done: int  # stored from an earlier run, not embedded again
    embedded: int  # embedded by this run
    deleted: int  # points removed because no chunk wants them
    tokens: int  # as counted by the embedder during this run
    requests: int
    elapsed_seconds: float
    stored: int  # points in the collection at the end


def select_chunks(files: Sequence[SourceFile], include_tests: bool = True) -> list[Chunk]:
    """The chunks to index, in file order; test files are left out unless `include_tests`."""
    return [chunk for file in files if include_tests or not file.is_test for chunk in file.chunks]


def index_chunks(
    chunks: Sequence[Chunk],
    embedder: Embedder,
    store: ChunkStore,
    group_size: int = GROUP_SIZE,
    on_progress: Callable[[int, int], None] | None = None,
) -> IndexResult:
    """Make the collection hold `chunks`, embedding only what it does not hold yet.

    `on_progress(done, total)` is called after each stored group, `done` counting the chunks that
    were already there. The collection must exist (`store.ensure()`).
    """
    started = time.monotonic()
    before = (embedder.stats.tokens, embedder.stats.requests)
    stored = store.existing()
    texts = {chunk.id: embedding_text(chunk) for chunk in chunks}
    wanted = {point_id(chunk.id) for chunk in chunks}

    todo = [c for c in chunks if stored.get(point_id(c.id)) != text_hash(texts[c.id])]
    already_done = len(chunks) - len(todo)
    stale = [pid for pid in stored if pid not in wanted]
    store.delete(stale)

    done = already_done
    if on_progress is not None:
        on_progress(done, len(chunks))
    for start in range(0, len(todo), group_size):
        group = todo[start : start + group_size]
        group_texts = [texts[c.id] for c in group]
        store.upsert(group, group_texts, embedder.embed_documents(group_texts))
        done += len(group)
        if on_progress is not None:
            on_progress(done, len(chunks))

    return IndexResult(
        chunks=len(chunks),
        already_done=already_done,
        embedded=len(todo),
        deleted=len(stale),
        tokens=embedder.stats.tokens - before[0],
        requests=embedder.stats.requests - before[1],
        elapsed_seconds=time.monotonic() - started,
        stored=store.count(),
    )
