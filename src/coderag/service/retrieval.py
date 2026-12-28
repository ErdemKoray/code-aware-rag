"""Search and context for a question: the steps `rag search`, `rag context` and the API share.

The question is embedded (unless only the words are searched), the channels are asked, their
rankings fused, and for a context the symbol graph adds what is near and the pack is made. These
functions take the open resources and do nothing else: no printing, no exit codes, no HTTP.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from coderag.context.build import ContextParams, build_context
from coderag.context.pack import Pack
from coderag.embed.base import Embedder
from coderag.index.fusion import FusedHit, FusionParams, hybrid_search
from coderag.index.store import ChunkStore

Mode = Literal["hybrid", "dense", "sparse"]


def retrieve_hits(
    store: ChunkStore,
    embedder: Embedder | None,
    query: str,
    *,
    limit: int,
    fusion: FusionParams,
    mode: Mode = "hybrid",
    kinds: Sequence[str] | None = None,
    include_tests: bool = True,
    vector: list[float] | None = None,
) -> list[FusedHit]:
    """The best `limit` chunks for the query. A sparse search needs no embedder; with `vector`
    the query has been embedded already."""
    if mode == "sparse":
        hits = store.search_sparse(query, limit=limit, kinds=kinds, include_tests=include_tests)
        return [
            FusedHit(hit, None, rank, None, hit.score) for rank, hit in enumerate(hits, start=1)
        ]
    if vector is None:
        if embedder is None:
            raise ValueError("a dense or hybrid search needs an embedder")
        vector = embedder.embed_query(query)
    if mode == "dense":
        hits = store.search(vector, limit=limit, kinds=kinds, include_tests=include_tests)
        return [
            FusedHit(hit, rank, None, hit.score, None) for rank, hit in enumerate(hits, start=1)
        ]
    return hybrid_search(
        store,
        vector,
        query,
        limit=limit,
        params=fusion,
        kinds=tuple(kinds or ()),
        include_tests=include_tests,
    )


@dataclass(frozen=True, slots=True)
class Found:
    """A context and the search results it was made from (best first)."""

    hits: list[FusedHit]
    pack: Pack


def retrieve_context(
    store: ChunkStore,
    embedder: Embedder,
    graph: sqlite3.Connection,
    query: str,
    chosen: ContextParams,
    fusion: FusionParams,
    *,
    include_tests: bool = True,
    vector: list[float] | None = None,
) -> Found | None:
    """The context for a question and its search results: None when nothing was found or
    nothing fits the budget."""
    found = retrieve_hits(
        store,
        embedder,
        query,
        limit=chosen.expand.wanted_results,
        fusion=fusion,
        include_tests=include_tests,
        vector=vector,
    )
    results = [item.hit for item in found]
    pack = build_context(results, graph, store, chosen) if results else None
    return Found(found, pack) if pack is not None and pack.parts else None


def retrieve_pack(
    store: ChunkStore,
    embedder: Embedder,
    graph: sqlite3.Connection,
    query: str,
    chosen: ContextParams,
    fusion: FusionParams,
    *,
    include_tests: bool = True,
    vector: list[float] | None = None,
) -> Pack | None:
    """The context alone, for callers that do not show how it was found."""
    found = retrieve_context(
        store,
        embedder,
        graph,
        query,
        chosen,
        fusion,
        include_tests=include_tests,
        vector=vector,
    )
    return found.pack if found is not None else None
