"""Documentation in the context of a question (S23).

Documentation is searched in a collection of its own, so it never changes how code is ranked. How
it enters a context is one of the candidates of the rule in eval/README.md:

- `off`: it does not;
- `share`: it takes its part of the budget and the code is packed into the rest;
- `gate`: as `share`, but only when the documentation is clearly nearer to the question than the
  code is: its best cosine above the best cosine of the code by more than a margin;
- `extra`: the code context stays as it is and the documentation comes on top of the budget.

The documentation of a question is the first `DOCS_RESULTS` results of the hybrid search, packed
in the order of their rank into at most `DOCS_BUDGET` tokens. Both numbers were fixed before
anything was measured.

A request may also say what it wants itself (`SourceChoice`): the code alone, the documentation
alone, both, or the sections of the files that are neither (YAML, JSON, SQL, ..., S26). Those enter
a context only when they are asked for: how they are to be mixed in has not been measured yet.
"""

from collections.abc import Sequence
from typing import Literal

from coderag.chunking.model import ChunkKind
from coderag.context.pack import Pack, Piece, pack
from coderag.index.fusion import FusionParams, hybrid_search
from coderag.index.store import ChunkStore, Hit

DocsMode = Literal["off", "share", "gate", "extra", "only"]  # "only": asked for, never a default
SourceChoice = Literal["auto", "code", "docs", "all", "sections"]
DOCS_RESULTS = 5
DOCS_BUDGET = 1_500
DOCS_REASON = "documentation result"  # how a block of documentation says why it is there
SECTIONS_REASON = "section result"


def docs_mode(sources: SourceChoice, default: DocsMode) -> DocsMode:
    """How documentation enters the context of a request: "auto" follows the settings."""
    chosen: dict[SourceChoice, DocsMode] = {
        "code": "off",
        "docs": "only",
        "all": "share",
        "sections": "only",  # with the store of the sections
    }
    return chosen.get(sources, default)


def docs_hits(
    store: ChunkStore,
    vector: Sequence[float],
    query: str,
    fusion: FusionParams,
    limit: int = DOCS_RESULTS,
) -> list[Hit]:
    return [item.hit for item in hybrid_search(store, vector, query, limit=limit, params=fusion)]


def _reason(hit: Hit) -> str:
    return SECTIONS_REASON if hit.kind == ChunkKind.SECTION else DOCS_REASON


def docs_pack(hits: Sequence[Hit], budget: int = DOCS_BUDGET) -> Pack:
    """The documentation sections that fit, the best ranked first."""
    pieces = [
        Piece(hit, f"{_reason(hit)} {rank}", rank - 1) for rank, hit in enumerate(hits, start=1)
    ]
    return pack(pieces, budget)


def gate_gap(code: ChunkStore, docs: ChunkStore, vector: Sequence[float]) -> float | None:
    """How much nearer to the question the documentation is than the code (cosine of the best of
    each); None when there is no documentation."""
    best_docs = docs.search(vector, limit=1)
    if not best_docs:
        return None
    best_code = code.search(vector, limit=1)
    return best_docs[0].score - (best_code[0].score if best_code else 0.0)


def joined(code: Pack, documentation: Pack, budget: int) -> Pack:
    """One context of both, the code first. The blocks of each keep their own order."""
    return Pack(
        code.parts + documentation.parts,
        code.tokens + documentation.tokens,
        budget,
        code.left_out + documentation.left_out,
    )
