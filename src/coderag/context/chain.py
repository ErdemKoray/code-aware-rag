"""Follow the chain of a question: screen, request, endpoint, service, data (S30).

A question about a feature needs code of every layer, and a search finds only some of it. The graph
knows how the layers hang together: which function sends which request, which endpoint answers it,
what the endpoint calls and which tables that uses. The walk starts from the first search results,
from all of them and not only from the best one, and goes along these links alone:

- **down**: from a screen to the function that sends a request, to the endpoint that surely answers
  it, to what the endpoint calls, to the entity that is used. A part of a screen that sends nothing
  itself goes by way of the component that shows it;
- **up** along the same links: from a service to the endpoint that leads to it (never to callers in
  general), from an endpoint to the requests, from a request to the component that sends it. What is
  reached upwards behind the API may go down again, for the other services of the same endpoint; a
  screen may not, its other requests belong to other chains.

Every result gives the walk a weight by its rank. At a fork the weight is divided, and **the
question decides how**: by the vectors and the words that are in the index already, and by the words
of the name. Nothing is embedded and no model is asked. What gets much weight, from several results
or by a way without forks, is the chain of the question. `question=None` divides evenly; that is the
control of the measurement and no setting.

It does not run away: at most `STEPS` steps and `CHUNKS` chunks, and it ends at entities, tables,
the context class and at helpers that are called from many places.

Where no adapter reads the endpoints (an Express server, say) the links to the data are all that is
known of the chain on the server; there the callers of what leads to the data count as its way up.
"""

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Literal

from coderag.graph.related import symbol_of_chunk
from coderag.graph.schema import has_table
from coderag.index.fusion import FusionParams, fuse
from coderag.index.sparse import tokenize
from coderag.index.store import ChunkStore, Hit

STEPS = 4  # links from a search result
CHUNKS = 12  # that the walk adds
MANY = 10  # a helper with so many callers belongs to no chain: the walk ends there
_RANK = 10  # flattens the weight of the results, as RRF_K does in the search
_NEAR = 2_000  # chunks looked at around the results
_CLASSES = frozenset({"class", "interface", "struct", "enum"})


class Layer(StrEnum):
    """The layers of the chain, from the user to the data."""

    SCREEN = "screen"
    REQUEST = "request"
    ENDPOINT = "endpoint"
    SERVICE = "service"
    DATA = "data"


@dataclass(frozen=True, slots=True)
class Question:
    text: str
    vector: Sequence[float]
    fusion: FusionParams = field(default_factory=FusionParams)


@dataclass(frozen=True, slots=True)
class Node:
    id: int
    path: str
    qualname: str
    name: str
    kind: str
    line: int
    chunk_id: str | None  # of its own, or the one it stands in

    @property
    def label(self) -> str:
        return f"{self.path}::{self.qualname}"


@dataclass(frozen=True, slots=True)
class Link:
    """A chunk on the chain, and why it is there."""

    chunk_id: str
    layer: Layer
    reason: str


Way = Literal["start", "up", "down"]


class ChainGraph:
    """The links of the chain in a symbol graph. Code of tests is no part of it."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        held = "LEFT JOIN held_in h ON h.symbol_id = s.id"
        self.nodes = {
            row[0]: Node(*row)
            for row in connection.execute(
                "SELECT s.id, f.path, s.qualname, s.name, s.kind, s.start_line,"
                f" COALESCE(s.chunk_id, h.chunk_id) FROM symbols s {held}"
                " JOIN files f ON f.id = s.file_id WHERE NOT f.is_test AND s.kind != 'module'"
            )
        }
        self.calls: dict[int, dict[int, None]] = defaultdict(dict)
        self.callers: dict[int, dict[int, None]] = defaultdict(dict)
        for source, target in connection.execute(
            "SELECT caller_id, target_id FROM calls WHERE target_id IS NOT NULL"
            " UNION ALL SELECT c.caller_id, o.target_id FROM call_candidates o"
            " JOIN calls c ON c.id = o.call_id"
            " UNION ALL SELECT owner_id, target_id FROM depends WHERE target_id IS NOT NULL"
            " ORDER BY 1, 2"
        ):
            if source != target and source in self.nodes and target in self.nodes:
                self.calls[source][target] = None
                self.callers[target][source] = None
        # A call whose path is not known, or that goes to another server, is no link of a chain.
        self.requests: dict[int, dict[int, None]] = defaultdict(dict)
        self.asked: dict[int, dict[int, None]] = defaultdict(dict)  # endpoint -> requests
        self.paths: dict[int, set[str]] = defaultdict(set)
        for source, path, target in connection.execute(
            "SELECT a.symbol_id, a.path, COALESCE(e.handler_id, e.symbol_id)"
            " FROM api_calls a JOIN api_links l ON l.call_id = a.id"
            " LEFT JOIN api_link_endpoints o ON o.call_id = a.id AND l.status = 'matched'"
            " LEFT JOIN endpoints e ON e.id = o.endpoint_id"
            " WHERE COALESCE(l.reason, '') NOT IN ('open', 'external')"
            " ORDER BY a.symbol_id, a.start_line, a.id, o.position"
        ):
            if source not in self.nodes:
                continue
            found = self.requests[source]
            self.paths[source].add(path or "")
            if target in self.nodes:
                found[target] = None
                self.asked[target][source] = None
        self.endpoints: set[int] = set()
        self.listing: set[int] = set()  # what only lists endpoints, as `MapUserEndpoints` does
        for place, handler, path in connection.execute(
            "SELECT symbol_id, handler_id, path FROM endpoints ORDER BY id"
        ):
            answers = place if handler is None else handler
            if answers in self.nodes:
                self.endpoints.add(answers)
                self.paths[answers].add(path)
            self.listing.add(place)
        self.listing -= self.endpoints
        units = connection.execute("SELECT symbol_id, role FROM ui_units ORDER BY id").fetchall()
        self.screens = {symbol for symbol, role in units if role == "component"}
        self.uses: dict[int, dict[int, None]] = defaultdict(dict)
        self.ends: set[int] = set()  # entities, tables and context classes
        for symbol, entity, store in connection.execute(
            "SELECT symbol_id, entity_id, store_id FROM data_access ORDER BY start_line, id"
        ):
            if symbol not in self.nodes:
                continue
            used = self.uses[symbol]
            for end in (entity, store):
                if end in self.nodes:
                    used[end] = None
                    self.ends.add(end)
        self.front = self._closure(self.requests, self.callers)  # what leads to a request
        shown = {symbol for symbol, _ in units if symbol in self.nodes}
        self.seen = self._closure(self.front | shown, self.calls) - self.endpoints
        self.behind = self._closure(self.endpoints, self.calls)
        self.to_data = self._closure(self.uses, self.callers) if not self.endpoints else set()

    def _closure(self, starts: Iterable[int], links: Mapping[int, Mapping[int, None]]) -> set[int]:
        found = set(starts)
        edge = sorted(found)
        for _ in range(STEPS):
            edge = [
                after
                for one in edge
                if not self.is_helper(one)
                for after in links.get(one, ())
                if after not in found and not found.add(after)
            ]
        return found

    def is_helper(self, node: int) -> bool:
        """Whether it is called from many places, as `formatDate` is: no part of one chain."""
        if node in self.requests or node in self.endpoints:
            return False
        return len(self.callers.get(node, ())) >= MANY

    def layer(self, node: int) -> Layer | None:
        """None for what is no part of a chain."""
        if node in self.listing or self.is_helper(node):
            return None
        if node in self.requests:
            return Layer.REQUEST
        if node in self.seen:
            return Layer.SCREEN
        if node in self.endpoints:
            return Layer.ENDPOINT
        return Layer.DATA if node in self.uses or node in self.ends else Layer.SERVICE

    def following(self, node: int, way: Way) -> list[tuple[Way, list[int]]]:
        """Where the chain goes on from a definition: the ways that are open, each with what can be
        chosen on it."""
        if node in self.ends or node in self.listing or self.is_helper(node):
            return []
        below, above = self.calls.get(node, ()), self.callers.get(node, ())
        ways: list[tuple[Way, Iterable[int]]] = []
        if node in self.front:
            if way != "up":
                ways.append(("down", self.requests.get(node, ())))
                ways.append(("down", [n for n in below if n in self.front]))
            if way != "down" and node not in self.screens:
                ways.append(("up", above))
        elif node in self.seen:
            if way == "start":
                ways.append(("down", [n for n in above if n in self.front]))
        else:
            ways.append(("down", below))
            ways.append(("down", self.uses.get(node, ())))
            if way != "down" and node in self.endpoints:
                ways.append(("up", self.asked.get(node, ())))
            elif way != "down" and self.endpoints:
                ways.append(("up", [n for n in above if n in self.behind]))
            elif way != "down" and node in self.to_data:
                ways.append(("up", [n for n in above if n in self.to_data]))
        return [(direction, list(found)) for direction, found in ways if found]


def has_chain(connection: sqlite3.Connection) -> bool:
    """Whether the graph has calls of a front end, so that there is a chain to follow."""
    if not has_table(connection, "api_links"):
        return False
    return connection.execute("SELECT 1 FROM api_links LIMIT 1").fetchone() is not None


# --- the question --------------------------------------------------------------------------------


def _stem(word: str) -> str:
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word.removesuffix(ending)
    return word


def _words(text: str) -> set[str]:
    return {_stem(word) for word in tokenize(text)}


@dataclass(frozen=True, slots=True)
class Judge:
    """How well a definition fits the question, and which of its chunks fits best."""

    fits: Callable[[int], float]
    chunk: Callable[[int], str | None]


def judge(
    graph: ChainGraph, near: Iterable[int], store: ChunkStore, question: Question | None
) -> Judge:
    """By the rank of its chunks among those around the results, in the vectors and in the words, as
    the search fuses them; and by how many words of its name or its path the question has."""
    if question is None:
        return Judge(lambda node: 1.0, lambda node: graph.nodes[node].chunk_id)
    nodes = [graph.nodes[node] for node in sorted(near)]
    named = {(node.path, node.qualname): node.id for node in nodes}
    held = {node.chunk_id for node in nodes}
    paths = sorted({node.path for node in nodes})

    def own(hits: Sequence[Hit]) -> list[Hit]:
        return [h for h in hits if h.chunk_id in held or (h.path, h.qualified_name) in named]

    dense = own(store.search(question.vector, limit=_NEAR, paths=paths)) if paths else []
    sparse = own(store.search_sparse(question.text, limit=_NEAR, paths=paths)) if paths else []
    found = fuse(dense, sparse, question.fusion)
    scores = {one.hit.chunk_id: one.score for one in found}
    parts: dict[int, str] = {}  # the best part of a definition that was cut into several chunks
    for one in found:
        node = named.get((one.hit.path, one.hit.qualified_name or ""))
        if node is not None:
            parts.setdefault(node, one.hit.chunk_id)
    asked = _words(question.text)

    def chunk(node: int) -> str | None:
        return parts.get(node) or graph.nodes[node].chunk_id

    def fits(node: int) -> float:
        own_words = _words(graph.nodes[node].name)
        names = [own_words, *(_words(path) for path in sorted(graph.paths.get(node, ())))]
        shared = max((len(words & asked) / len(words) for words in names if words), default=0.0)
        return scores.get(chunk(node) or "", 0.0) * (1 + shared)

    return Judge(fits, chunk)


# --- the walk ------------------------------------------------------------------------------------


def starts(
    connection: sqlite3.Connection, graph: ChainGraph, results: Sequence[Hit]
) -> list[list[int]]:
    """The definitions of the chain that each result shows: its own, those of a class, or those that
    stand in a chunk without one."""
    by_path: dict[str, list[Node]] = defaultdict(list)
    for node in graph.nodes.values():
        by_path[node.path].append(node)
    found = []
    for hit in results:
        symbol = symbol_of_chunk(connection, hit.chunk_id, hit.path, hit.qualified_name)
        here = by_path.get(hit.path, [])
        if symbol is None:
            own = [node.id for node in here if node.chunk_id == hit.chunk_id]
        elif symbol.kind in _CLASSES and symbol.id not in graph.ends:
            inside = f"{symbol.qualname}."
            own = [node.id for node in here if node.qualname.startswith(inside)]
        else:
            own = [symbol.id] if symbol.id in graph.nodes else []
        found.append(own)
    return found


def _near(graph: ChainGraph, seeds: Iterable[int]) -> set[int]:
    """Everything the walk can come to."""
    seen: set[tuple[int, Way]] = {(seed, "start") for seed in seeds}
    edge = sorted(seen)
    for _ in range(STEPS):
        after = {
            (node, direction)
            for one, way in edge
            for direction, found in graph.following(one, way)
            for node in found
        }
        edge = sorted(after - seen)
        seen |= after
    return {node for node, _ in seen}


def _divided(weight: float, among: Sequence[int], fits: Callable[[int], float]) -> list[float]:
    marks = [fits(node) for node in among]
    whole = sum(marks)
    return [weight * (mark / whole if whole else 1 / len(among)) for mark in marks]


def follow(
    connection: sqlite3.Connection,
    store: ChunkStore,
    results: Sequence[Hit],
    question: Question | None,
) -> list[Link]:
    """The chunks of the chain, the best first: also those that are search results themselves, and
    of the others at most `CHUNKS`."""
    graph = ChainGraph(connection)
    seeds = starts(connection, graph, results)
    near = _near(graph, {node for own in seeds for node in own})
    by = judge(graph, near, store, question)
    weight: dict[int, float] = defaultdict(float)
    origin: dict[int, _Origin] = {}
    at: dict[tuple[int, Way], float] = defaultdict(float)
    for rank, own in enumerate(seeds, start=1):
        for node, part in zip(own, _divided(1 / (_RANK + rank), own, by.fits), strict=True):
            at[node, "start"] += part
            weight[node] += part
            origin.setdefault(node, _Origin(part, node, rank))
    first = set(origin)
    linked: set[int] = set()
    for _ in range(STEPS):
        after: dict[tuple[int, Way], float] = defaultdict(float)
        for (node, way), held in sorted(at.items()):
            ways = graph.following(node, way)
            for direction, among in ways:
                shares = _divided(held / len(ways), among, by.fits)
                for target, share in zip(among, shares, strict=True):
                    after[target, direction] += share
                    known = origin.get(target)
                    if known is None or (known.share < share and target not in first):
                        origin[target] = replace(origin[node], share=share)
        for (node, _), held in after.items():
            weight[node] += held
            linked.add(node)
        at = after
    shown = {hit.chunk_id for hit in results}
    # A method of a class that was found is where the walk begins, and a piece only by a link.
    able = {
        node: held for node, held in weight.items() if node in linked or by.chunk(node) in shown
    }
    return _chosen(graph, able, origin, by, shown)


@dataclass(frozen=True, slots=True)
class _Origin:
    """The result that gave a definition most of its weight, for the reader of the context."""

    share: float
    node: int
    rank: int


def _chosen(
    graph: ChainGraph,
    weight: Mapping[int, float],
    origin: Mapping[int, _Origin],
    by: Judge,
    there: set[str],
) -> list[Link]:
    def order(node: int) -> tuple[float, str, int, int]:
        one = graph.nodes[node]
        return (-round(weight[node] * by.fits(node), 12), one.path, one.line, one.id)

    links: dict[str, Link] = {}
    for node in sorted(weight, key=order):
        chunk_id = by.chunk(node)
        # The class of a value that is only built says little; that of an entity is a table.
        plain_class = graph.nodes[node].kind in _CLASSES and node not in graph.ends
        layer = graph.layer(node)
        if chunk_id is None or chunk_id in links or plain_class or layer is None:
            continue
        came = origin[node]
        reason = f"{layer} of {graph.nodes[came.node].label} (result {came.rank})"
        links[chunk_id] = Link(chunk_id, layer, reason)
    # The limit does not cost a layer its only piece: the best one of each is counted first.
    best = {link.layer: link.chunk_id for link in reversed(links.values())}
    new = sorted((one for one in links if one not in there), key=lambda c: c not in best.values())
    kept = there | set(new[:CHUNKS])
    return [link for link in links.values() if link.chunk_id in kept]
