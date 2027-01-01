"""The context for a question: search results, what the graph adds, packed (S14)."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field

from coderag.config import Settings
from coderag.context.chain import Question
from coderag.context.expand import ExpandParams, expand
from coderag.context.pack import Pack, pack
from coderag.index.store import ChunkStore, Hit


@dataclass(frozen=True, slots=True)
class ContextParams:
    expand: ExpandParams = field(default_factory=ExpandParams)
    budget: int = 8_000  # tokens

    def __post_init__(self) -> None:
        if self.budget < 1:
            raise ValueError("the budget must be at least 1 token")

    @classmethod
    def from_settings(cls, settings: Settings) -> "ContextParams":
        return cls(
            expand=ExpandParams(
                seeds=settings.context_seed_results,
                per_result=settings.context_expand_per_result,
                fill_to=settings.context_fill_results,
                links=settings.context_links,
            ),
            budget=settings.context_token_budget,
        )


def build_context(
    results: Sequence[Hit],
    graph: sqlite3.Connection,
    store: ChunkStore,
    params: ContextParams | None = None,
    question: Question | None = None,
) -> Pack:
    """The pack for the search results of a question (best first)."""
    params = params or ContextParams()
    return pack(expand(results, graph, store, params.expand, question), params.budget)
