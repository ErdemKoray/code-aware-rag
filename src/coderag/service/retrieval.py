"""Search and context for a question: the steps `rag search`, `rag context` and the API share.

The question is embedded (unless only the words are searched), the channels are asked, their
rankings fused, and for a context the symbol graph adds what is near and the pack is made. These
functions take the open resources and do nothing else: no printing, no exit codes, no HTTP.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from coderag.context.build import ContextParams, build_context
from coderag.context.chain import Question
from coderag.context.docs import (
    DOCS_BUDGET,
    DocsMode,
    docs_hits,
    docs_pack,
    gate_gap,
    joined,
)
from coderag.context.pack import Pack
from coderag.embed.base import Embedder
from coderag.index.fusion import FusedHit, FusionParams, hybrid_search
from coderag.index.store import ChunkStore
from coderag.tracer.tools import Place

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


def search_all(code: list[FusedHit], documentation: list[FusedHit], limit: int) -> list[FusedHit]:
    """The results of code and documentation as one list, by rank and the code first. Their
    scores come from different collections, so they are not compared."""
    merged: list[FusedHit] = []
    for place in range(max(len(code), len(documentation))):
        merged += code[place : place + 1] + documentation[place : place + 1]
    return merged[:limit]


TRACE_CODE, TRACE_SECTIONS = 6, 2  # results of one search of a trace


def trace_places(
    code: ChunkStore,
    sections: ChunkStore | None,
    embedder: Embedder,
    query: str,
    vector: list[float],
    fusion: FusionParams,
) -> list[Place]:
    """What the search tool of a trace finds: code, and beside it what is neither code nor
    documentation (a schema, a configuration). Code of tests is no step of a chain."""
    return [
        Place(one.hit.path, one.hit.start_line, one.hit.end_line, one.hit.qualified_name or "")
        for store, limit in ((code, TRACE_CODE), (sections, TRACE_SECTIONS))
        if store is not None
        for one in retrieve_hits(
            store,
            embedder,
            query,
            limit=limit,
            fusion=fusion,
            include_tests=False,
            vector=vector,
        )
    ]


def _documentation(
    store: ChunkStore,
    docs: ChunkStore | None,
    query: str,
    vector: list[float],
    chosen: ContextParams,
    fusion: FusionParams,
    mode: DocsMode,
    margin: float,
) -> Pack | None:
    """The documentation that goes into the context, packed (None: none)."""
    if docs is None or mode == "off":
        return None
    if mode == "gate":
        gap = gate_gap(store, docs, vector)
        if gap is None or gap <= margin:
            return None
    if mode == "only":
        hits = docs_hits(docs, vector, query, fusion, chosen.expand.wanted_results)
        packed = docs_pack(hits, chosen.budget)
    else:
        packed = docs_pack(docs_hits(docs, vector, query, fusion), min(DOCS_BUDGET, chosen.budget))
    return packed if packed.parts else None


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
    docs: ChunkStore | None = None,
    docs_mode: DocsMode = "off",
    docs_margin: float = 0.0,
) -> Found | None:
    """The context for a question and its search results: None when nothing was found or
    nothing fits the budget. `docs` is the store of the documentation, which enters as
    `docs_mode` says (context/docs.py); the search results are those of the code."""
    if vector is None:
        vector = embedder.embed_query(query)
    documentation = _documentation(
        store, docs, query, vector, chosen, fusion, docs_mode, docs_margin
    )
    if docs_mode == "only":
        return Found([], documentation) if documentation is not None else None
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
    params = chosen
    if documentation is not None and docs_mode != "extra":  # the code gets what is left
        params = replace(chosen, budget=max(1, chosen.budget - documentation.tokens))
    question = Question(query, vector, fusion)
    pack = build_context(results, graph, store, params, question) if results else None
    if documentation is not None:
        if pack is None:
            pack = documentation
        else:
            above = documentation.budget if docs_mode == "extra" else 0
            pack = joined(pack, documentation, chosen.budget + above)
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
    docs: ChunkStore | None = None,
    docs_mode: DocsMode = "off",
    docs_margin: float = 0.0,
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
        docs=docs,
        docs_mode=docs_mode,
        docs_margin=docs_margin,
    )
    return found.pack if found is not None else None
