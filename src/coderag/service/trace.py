"""How an answer's context came about, as data a page can draw (S21).

A pack says why each block is in it with a sentence made for the model ("search result 3", "callee
of app/main.py::read_items (result 1)"). A reader who wants to see how the answer was made needs
the same facts in parts: the place of a block in each search channel, the result the symbol graph
reached it from, and which pieces of the repository it is made of. Nothing is searched again here:
the trace is read from the hits and the pack the answer was written from.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from coderag.context.docs import DOCS_REASON, SECTIONS_REASON
from coderag.context.pack import Pack, Part
from coderag.index.fusion import FusedHit
from coderag.index.manifest import Entry

Origin = Literal["search", "graph", "fill", "docs"]

RESULT = re.compile(r"search result (\d+)")
LINK = re.compile(r"(\w+) of (.+) \(result (\d+)\)")


@dataclass(frozen=True, slots=True)
class TraceLink:
    """The graph brought a block because of a search result."""

    relation: str  # "class", "dependency", "callee" or "caller"
    of: str  # the label of the result's symbol, `path::qualified.name`
    result: int  # the place of that result


@dataclass(frozen=True, slots=True)
class TraceBlock:
    path: str
    start_line: int
    end_line: int
    names: tuple[str, ...]
    origin: Origin
    result: int | None  # its best place in the fused search; None when only the graph has it
    dense_rank: int | None  # the places of that result in the two channels
    sparse_rank: int | None
    links: tuple[TraceLink, ...]
    pieces: tuple[int, ...]  # its chunks, as places in the repository's list of them


@dataclass(frozen=True, slots=True)
class Trace:
    blocks: tuple[TraceBlock, ...]  # in the order of the context
    seeds: int  # the search results that go in first
    tokens: int
    budget: int
    left_out: int  # pieces that did not fit
    pieces: int  # chunks in the index (0 when that is not known)
    source_pieces: int  # those that are not tests; they come first in the list


@dataclass(frozen=True, slots=True)
class PieceMap:
    """Every chunk of the index in one list: the code first, then its tests, by file and line."""

    places: Mapping[str, int]  # chunk id -> place, from 0
    source: int  # how many of them are not tests


NO_PIECES = PieceMap({}, 0)


def piece_map(entries: Sequence[Entry]) -> PieceMap:
    ordered = sorted(entries, key=lambda e: (e.is_test, e.path, e.start_line, e.chunk_id))
    return PieceMap(
        {entry.chunk_id: place for place, entry in enumerate(ordered)},
        sum(not entry.is_test for entry in ordered),
    )


def _block(part: Part, hits: Sequence[FusedHit], seeds: int, pieces: PieceMap) -> TraceBlock:
    # a chunk reached twice has both reasons in one string
    reasons = [reason for joined in part.reasons for reason in joined.split("; ")]
    results = sorted(int(m[1]) for reason in reasons if (m := RESULT.fullmatch(reason)))
    links = tuple(
        TraceLink(m[1], m[2], int(m[3])) for reason in reasons if (m := LINK.fullmatch(reason))
    )
    best = results[0] if results else None
    origin: Origin = "fill"
    if any(reason.startswith((DOCS_REASON, SECTIONS_REASON)) for reason in reasons):
        origin = "docs"
    elif best is not None and best <= seeds:
        origin = "search"
    elif links:
        origin = "graph"
    hit = hits[best - 1] if best is not None and best <= len(hits) else None
    return TraceBlock(
        path=part.path,
        start_line=part.start_line,
        end_line=part.end_line,
        names=part.names,
        origin=origin,
        result=best,
        dense_rank=hit.dense_rank if hit else None,
        sparse_rank=hit.sparse_rank if hit else None,
        links=links,
        pieces=tuple(sorted(pieces.places[i] for i in part.chunk_ids if i in pieces.places)),
    )


def trace_of(
    pack: Pack, hits: Sequence[FusedHit], seeds: int, pieces: PieceMap = NO_PIECES
) -> Trace:
    return Trace(
        blocks=tuple(_block(part, hits, seeds, pieces) for part in pack.parts),
        seeds=seeds,
        tokens=pack.tokens,
        budget=pack.budget,
        left_out=len(pack.left_out),
        pieces=len(pieces.places),
        source_pieces=pieces.source,
    )
