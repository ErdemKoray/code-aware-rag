"""The configurations the ablation compares, and how each one searches and builds its context
(S18).

Every configuration is measured the same way (`rag eval --answers`): the golden questions are
searched, a context is packed within the same token budget, the answer is written from it and the
judge scores it. They differ in four things only: how the repository is cut into chunks, how it is
searched, whether the symbol graph adds to the results and whether a reranker reorders them.

The numbered configurations each change one thing from the one before, so the difference between
two neighbours is what that thing adds. The `b` configurations are a control: without the graph a
context holds only the first ten results, and ten fixed-size chunks are much more text than ten
structural ones, so these fill the whole budget with results for both kinds of chunk. `3b` also
asks what the graph is compared with: the room it uses, filled with more search results instead.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from coderag.context.build import ContextParams, build_context
from coderag.context.expand import ExpandParams
from coderag.context.pack import Pack
from coderag.embed.base import Embedder
from coderag.index.fusion import FusionParams
from coderag.index.store import ChunkStore, Hit
from coderag.rerank.base import Reranker
from coderag.rerank.documents import DocumentOf
from coderag.rerank.pipeline import rerank_hits
from coderag.service.retrieval import retrieve_hits

FILL_SEEDS = 50  # results offered to the pack when a configuration fills the budget


@dataclass(frozen=True, slots=True)
class AblationConfig:
    key: str
    name: str
    chunks: Literal["fixed", "ast"]
    mode: Literal["dense", "hybrid"]
    graph: bool = False
    rerank: bool = False
    fill: bool = False  # the context takes results until the budget is full
    top_up: bool = False  # further results fill what the results and the graph leave (S19)


CONFIGS = (
    AblationConfig("1", "fixed-size chunks, dense", "fixed", "dense"),
    AblationConfig("2", "AST chunks, dense", "ast", "dense"),
    AblationConfig("3", "AST chunks, hybrid", "ast", "hybrid"),
    AblationConfig("4", "AST chunks, hybrid, graph (default)", "ast", "hybrid", graph=True),
    AblationConfig("5", "4 + rerank", "ast", "hybrid", graph=True, rerank=True),
    AblationConfig("1b", "fixed-size chunks, dense, budget filled", "fixed", "dense", fill=True),
    AblationConfig("2b", "AST chunks, dense, budget filled", "ast", "dense", fill=True),
    AblationConfig("3b", "AST chunks, hybrid, budget filled", "ast", "hybrid", fill=True),
)
CONFIG_KEYS = tuple(config.key for config in CONFIGS)


def chosen_configs(keys: str | None) -> tuple[AblationConfig, ...]:
    """The configurations named in a comma-separated list, in their fixed order (all: None)."""
    if keys is None:
        return CONFIGS
    wanted = {key.strip() for key in keys.split(",") if key.strip()}
    unknown = sorted(wanted - set(CONFIG_KEYS))
    if unknown or not wanted:
        raise ValueError(
            f"unknown configuration {', '.join(unknown)!r}; choose from {', '.join(CONFIG_KEYS)}"
        )
    return tuple(config for config in CONFIGS if config.key in wanted)


def context_params(config: AblationConfig, base: ContextParams) -> ContextParams:
    """The context settings of a configuration: the budget is the same for all of them."""
    return ContextParams(
        expand=ExpandParams(
            seeds=FILL_SEEDS if config.fill else base.expand.seeds,
            per_result=base.expand.per_result if config.graph else 0,
            relations=base.expand.relations,
            # Pinned here, so the measured configurations do not change with the settings.
            fill_to=FILL_SEEDS if config.top_up else 0,
            links=base.expand.links,
        ),
        budget=base.budget,
    )


@dataclass(frozen=True, slots=True)
class Reranking:
    reranker: Reranker
    document_of: DocumentOf
    candidates: int


RankedSearch = Callable[[str, int], list[Hit]]  # a question and how many results


def ranked_search(
    config: AblationConfig,
    store: ChunkStore,
    embedder: Embedder,
    fusion: FusionParams,
    reranking: Reranking | None = None,
) -> RankedSearch:
    """The search of a configuration, on the store that holds its kind of chunk."""
    if config.rerank and reranking is None:
        raise ValueError(f"configuration {config.key} needs a reranker")

    def search(question: str, limit: int) -> list[Hit]:
        reorder = reranking if config.rerank else None
        found = retrieve_hits(
            store,
            embedder,
            question,
            limit=reorder.candidates if reorder else limit,
            fusion=fusion,
            mode=config.mode,
        )
        hits = [item.hit for item in found]
        if reorder is None:
            return hits
        ranked, _ = rerank_hits(reorder.reranker, question, hits, reorder.document_of, limit)
        return [item.hit for item in ranked]

    return search


def pack_maker(
    search: RankedSearch,
    store: ChunkStore,
    graph: sqlite3.Connection,
    params: ContextParams,
) -> Callable[[str], Pack | None]:
    """The context of a question for a configuration (None: nothing found or nothing fits)."""

    def pack_for(question: str) -> Pack | None:
        results = search(question, params.expand.wanted_results)
        pack = build_context(results, graph, store, params) if results else None
        return pack if pack is not None and pack.parts else None

    return pack_for
