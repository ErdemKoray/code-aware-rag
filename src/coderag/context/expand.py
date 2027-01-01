"""Add to the search results the chunks the symbol graph says they need (S14).

A result is a chunk; the graph knows what the chunk's symbol is part of and what it works with
(`graph.related`): the class of a method, the dependencies of an endpoint, the functions it
calls, the code that calls it. For each of the first results a few of these chunks are added,
`per_result` at most, taken in turn from each relation (a class, a dependency, a callee, a
caller, then the second of each ...) so that one relation with twenty members does not crowd the
others out. The chunks of the results themselves are never added again.

The pieces come out in the order the pack takes them: the results in their order, then the added
chunks, those of the better result first, and last the further results that may fill what is left
of the budget (`fill_to`, S19). Those come after everything else, so they never push anything out.

With `links="chain"` (S30), and where the graph has calls of a front end, the graph does not add the
neighbours of each result but the chain of the question (`context.chain`): first the best results,
then the best piece of each layer, then the rest of the chain and of the results by turns.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import zip_longest
from typing import Literal, get_args

from coderag.context.chain import Layer, Question, follow, has_chain
from coderag.context.pack import Piece
from coderag.graph.related import (
    RELATIONS,
    Links,
    Related,
    related_symbols,
    symbol_of_chunk,
)
from coderag.index.store import ChunkStore, Hit

ContextLinks = Literal["names", "resolved", "requests", "chain"]  # CONTEXT_LINKS
CONTEXT_LINKS: tuple[ContextLinks, ...] = get_args(ContextLinks)
_BEFORE_CHAIN = 5  # results that stand before the chain


@dataclass(frozen=True, slots=True)
class ExpandParams:
    seeds: int = 10  # how many results are put in the context
    per_result: int = 2  # how many chunks the graph adds for each of them (0: none)
    relations: tuple[str, ...] = RELATIONS
    fill_to: int = 0  # results up to this place fill the room that is left (0: none)
    links: ContextLinks = "names"  # what is followed where there is a front end (CONTEXT_LINKS)
    # False: the chain divides evenly at a fork. The control of a measurement, not a setting.
    asks_at_forks: bool = True

    def __post_init__(self) -> None:
        if self.seeds < 0 or self.per_result < 0 or self.fill_to < 0:
            raise ValueError("seeds, per_result and fill_to must not be negative")
        unknown = set(self.relations) - set(RELATIONS)
        if unknown:
            raise ValueError(f"unknown relations: {', '.join(sorted(unknown))}")
        if self.links not in CONTEXT_LINKS:
            raise ValueError(f"unknown links: {self.links}")

    @property
    def wanted_results(self) -> int:
        """How many search results the context can use."""
        return max(self.seeds, self.fill_to)


def _in_turn(found: dict[str, list[Related]], limit: int) -> list[Related]:
    """The first of each relation, then the second of each, and so on, up to `limit`."""
    chosen: list[Related] = []
    depth = max((len(items) for items in found.values()), default=0)
    for index in range(depth):
        for items in found.values():
            if index < len(items) and len(chosen) < limit:
                chosen.append(items[index])
    return chosen


def chain_pieces(
    results: Sequence[Hit],
    graph: sqlite3.Connection,
    store: ChunkStore,
    params: ExpandParams,
    question: Question | None,
) -> list[Piece]:
    """The pieces of a context with the chain of the question; without one it is the control."""
    seeds = list(results[: params.seeds])
    place = {hit.chunk_id: number for number, hit in enumerate(seeds)}
    links = follow(graph, store, seeds, question)
    chunks = {
        hit.chunk_id: hit
        for hit in store.get_chunks([one.chunk_id for one in links if one.chunk_id not in place])
    }
    chain = [
        Piece(seeds[place[one.chunk_id]], f"search result {place[one.chunk_id] + 1}", 0)
        if one.chunk_id in place
        else Piece(chunks[one.chunk_id], one.reason, 0)
        for one in links
        if one.chunk_id in place or one.chunk_id in chunks
    ]
    layers = {one.chunk_id: one.layer for one in links}
    found = [Piece(hit, f"search result {rank}", 0) for rank, hit in enumerate(results, start=1)]
    best = [
        next((piece for piece in chain if layers[piece.hit.chunk_id] is layer), None)
        for layer in Layer
    ]
    by_turns = zip_longest(chain, found[_BEFORE_CHAIN : len(seeds)])
    ordered = [
        *found[: min(_BEFORE_CHAIN, len(seeds))],
        *(piece for piece in best if piece is not None),
        *(piece for pair in by_turns for piece in pair if piece is not None),
        *found[len(seeds) : params.fill_to],
    ]
    once = {piece.hit.chunk_id: piece for piece in reversed(ordered)}
    first = sorted(once.values(), key=ordered.index)
    return [replace(piece, priority=number) for number, piece in enumerate(first)]


def expand(
    results: Sequence[Hit],
    graph: sqlite3.Connection,
    store: ChunkStore,
    params: ExpandParams | None = None,
    question: Question | None = None,
) -> list[Piece]:
    """The pieces of a context: the first `seeds` results, then what the graph adds to them,
    then the results up to `fill_to`. The chain is followed for a question only."""
    params = params or ExpandParams()
    if params.links == "chain" and params.per_result and question and has_chain(graph):
        asked = question if params.asks_at_forks else None
        return chain_pieces(results, graph, store, params, asked)
    links: Links = "names" if params.links == "chain" else params.links
    seeds = list(results[: params.seeds])
    pieces = [
        Piece(hit, f"search result {rank}", rank - 1) for rank, hit in enumerate(seeds, start=1)
    ]
    # Behind every place the graph can use, so the filler is taken only from what is left.
    first_fill = len(seeds) * (1 + params.per_result)
    filler = [
        Piece(hit, f"search result {rank}", first_fill + offset)
        for offset, (rank, hit) in enumerate(
            enumerate(results[len(seeds) : params.fill_to], start=len(seeds) + 1)
        )
    ]
    if params.per_result == 0:
        return pieces + filler
    taken = {hit.chunk_id for hit in seeds}
    wanted: list[tuple[int, str, Related]] = []  # (result rank, label of the result, related)
    for rank, hit in enumerate(seeds, start=1):
        symbol = symbol_of_chunk(graph, hit.chunk_id, hit.path, hit.qualified_name)
        if symbol is None:
            continue
        found = related_symbols(graph, symbol, params.relations, links)
        # Only the first few of a relation can be chosen, so only those need their chunk.
        usable = {
            relation: [
                item for item in items if item.chunk_id is not None and item.chunk_id not in taken
            ][: params.per_result]
            for relation, items in found.items()
        }
        for item in _in_turn(usable, params.per_result * 2):
            wanted.append((rank, symbol.label, item))
    chunks = {
        hit.chunk_id: hit
        for hit in store.get_chunks([w[2].chunk_id for w in wanted if w[2].chunk_id])
    }
    added_for: dict[int, int] = {}
    for rank, label, item in wanted:
        chunk = chunks.get(item.chunk_id or "")
        if chunk is None or added_for.get(rank, 0) >= params.per_result:
            continue
        slot = added_for.get(rank, 0)
        added_for[rank] = slot + 1
        pieces.append(
            Piece(
                chunk,
                f"{item.relation} of {label} (result {rank})",
                len(seeds) + (rank - 1) * params.per_result + slot,
            )
        )
    return pieces + filler
