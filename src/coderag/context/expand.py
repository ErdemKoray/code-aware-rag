"""Add to the search results the chunks the symbol graph says they need (S14).

A result is a chunk; the graph knows what the chunk's symbol is part of and what it works with
(`graph.related`): the class of a method, the dependencies of an endpoint, the functions it
calls, the code that calls it. For each of the first results a few of these chunks are added,
`per_result` at most, taken in turn from each relation (a class, a dependency, a callee, a
caller, then the second of each ...) so that one relation with twenty members does not crowd the
others out. The chunks of the results themselves are never added again.

The pieces come out in the order the pack takes them: the results in their order, then the added
chunks, those of the better result first.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from coderag.context.pack import Piece
from coderag.graph.related import RELATIONS, Related, related_symbols, symbol_of_chunk
from coderag.index.store import ChunkStore, Hit


@dataclass(frozen=True, slots=True)
class ExpandParams:
    seeds: int = 10  # how many results are put in the context
    per_result: int = 3  # how many chunks the graph adds for each of them (0: none)
    relations: tuple[str, ...] = RELATIONS

    def __post_init__(self) -> None:
        if self.seeds < 0 or self.per_result < 0:
            raise ValueError("seeds and per_result must not be negative")
        unknown = set(self.relations) - set(RELATIONS)
        if unknown:
            raise ValueError(f"unknown relations: {', '.join(sorted(unknown))}")


def _in_turn(found: dict[str, list[Related]], limit: int) -> list[Related]:
    """The first of each relation, then the second of each, and so on, up to `limit`."""
    chosen: list[Related] = []
    depth = max((len(items) for items in found.values()), default=0)
    for index in range(depth):
        for items in found.values():
            if index < len(items) and len(chosen) < limit:
                chosen.append(items[index])
    return chosen


def expand(
    results: Sequence[Hit],
    graph: sqlite3.Connection,
    store: ChunkStore,
    params: ExpandParams | None = None,
) -> list[Piece]:
    """The pieces of a context: the first `seeds` results, then what the graph adds to them."""
    params = params or ExpandParams()
    seeds = list(results[: params.seeds])
    pieces = [
        Piece(hit, f"search result {rank}", rank - 1) for rank, hit in enumerate(seeds, start=1)
    ]
    if params.per_result == 0:
        return pieces
    taken = {hit.chunk_id for hit in seeds}
    wanted: list[tuple[int, str, Related]] = []  # (result rank, label of the result, related)
    for rank, hit in enumerate(seeds, start=1):
        symbol = symbol_of_chunk(graph, hit.chunk_id, hit.path, hit.qualified_name)
        if symbol is None:
            continue
        found = related_symbols(graph, symbol, params.relations)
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
    return pieces
