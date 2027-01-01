"""The links of a definition in the symbol graph, in both directions, each with how sure it is.

`certain` is an edge the graph resolved; `possible` is one of several candidates, or a call that
carries only the name. What the graph does not know is not here: then the model reads the code, and
its link says that it was read.
"""

import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from coderag.context.chain import MANY
from coderag.graph.query import SymbolInfo, callers_by_name
from coderag.graph.schema import has_table


class Certainty(StrEnum):
    CERTAIN = "certain"
    POSSIBLE = "possible"
    READ = "read"  # no edge of the graph: the model read it in the code


Direction = Literal["out", "in"]


@dataclass(frozen=True, slots=True)
class Relation:
    kind: str  # "calls", "sends a request to" ...: always said from the source to the target
    certainty: Certainty
    other: int | None  # the symbol at the other end; None when it is not in the repository
    text: str = ""  # how it is written in the code, or the path of the request


_CALLS = "calls"
_MAY_CALL = "may call"
_INJECTS = "depends on"
_ASKS = "sends a request to"
_USES = "uses the data of"
_EXTENDS = "extends"
_PROVIDES = "is provided by"
_SHOWS = "shows"

# (kind, certain, source column, target column, text, the rest of the query); each is asked with
# the source for `out` and with the target for `in`.
_EDGES: tuple[tuple[str, bool, str, str, str, str], ...] = (
    (_CALLS, True, "c.caller_id", "c.target_id", "c.callee", "FROM calls c"),
    (
        _MAY_CALL,
        False,
        "c.caller_id",
        "o.target_id",
        "c.callee || ' (' || o.through || ')'",
        "FROM call_candidates o JOIN calls c ON c.id = o.call_id",
    ),
    (_INJECTS, True, "d.owner_id", "d.target_id", "COALESCE(d.target, '')", "FROM depends d"),
    (_EXTENDS, True, "i.class_id", "i.target_id", "i.base", "FROM inherits i"),
    (_USES, True, "a.symbol_id", "a.entity_id", "a.operation", "FROM data_access a"),
    (_USES, True, "a.symbol_id", "a.store_id", "a.operation", "FROM data_access a"),
    (
        _USES,
        False,
        "a.symbol_id",
        "k.target_id",
        "a.operation",
        "FROM data_access a JOIN fact_candidates k ON k.fact_id = a.id",
    ),
    (_PROVIDES, True, "b.key_id", "b.provider_id", "b.mechanism", "FROM bindings b"),
    (_SHOWS, True, "u.symbol_id", "u.component_id", "u.path", "FROM ui_routes u"),
)
_REQUESTS = (
    "SELECT a.symbol_id, COALESCE(e.handler_id, e.symbol_id), l.status,"
    " COALESCE(a.method, '') || ' ' || COALESCE(a.path, ''), l.reason"
    " FROM api_calls a JOIN api_links l ON l.call_id = a.id"
    " LEFT JOIN api_link_endpoints o ON o.call_id = a.id"
    " LEFT JOIN endpoints e ON e.id = o.endpoint_id"
)


# What is known without the adapters, as CONTEXT_LINKS=names takes it: the calls of a file that an
# adapter reads are those tied by name alone, and nothing is known of requests, endpoints or data.
_BY_NAME = (
    "FROM (SELECT caller_id, target_id, callee FROM name_calls UNION ALL"
    " SELECT k.caller_id, k.target_id, k.callee FROM calls k JOIN symbols s ON s.id = k.caller_id"
    " WHERE s.file_id NOT IN (SELECT file_id FROM named_files)) c"
)
_WITHOUT_ADAPTERS = (
    (_CALLS, True, "c.caller_id", "c.target_id", "c.callee", _BY_NAME),
    (_EXTENDS, True, "i.class_id", "i.target_id", "i.base", "FROM inherits i"),
)


class Edges:
    """`adapters=False` is an arm of the evaluation (sprint 32), not a setting."""

    def __init__(self, connection: sqlite3.Connection, *, adapters: bool = True) -> None:
        self._db = connection
        self._adapters = adapters
        self._edges = _EDGES if adapters else _WITHOUT_ADAPTERS
        self._linked = adapters and has_table(connection, "api_links")

    def of(self, symbol: SymbolInfo, direction: Direction) -> list[Relation]:
        """What leads on from a definition (`out`), or to it (`in`): the sure ones first."""
        found = self._resolved(symbol.id, direction)
        known = {relation.other for relation in found}
        if direction == "in":
            for edge in callers_by_name(self._db, symbol):
                assert edge.symbol is not None
                if edge.symbol.id not in known:
                    known.add(edge.symbol.id)
                    written = f"{edge.text} (by name only)"
                    found.append(Relation(_MAY_CALL, Certainty.POSSIBLE, edge.symbol.id, written))
        return sorted(found, key=lambda relation: relation.certainty is not Certainty.CERTAIN)

    def onward(self, symbol: int) -> list[Relation]:
        """What a definition leads on to in the code of the repository, without its tests."""
        found = [one for one in self._resolved(symbol, "out") if one.other is not None]
        tests = {
            row[0]
            for row in self._db.execute(
                "SELECT s.id FROM symbols s JOIN files f ON f.id = s.file_id WHERE f.is_test"
                f" AND s.id IN ({', '.join('?' * len(found))})",
                [one.other for one in found],
            )
        }
        return [one for one in found if one.other not in tests]

    def unread(self, symbol: int, asks: bool) -> list[Relation]:
        """What a step surely leads on to: where a request goes (`asks`), or what does the work of
        a step on the server, without helpers that are called from everywhere."""
        return [
            one
            for one in self.onward(symbol)
            if one.certainty is Certainty.CERTAIN
            and (one.kind == _ASKS if asks else one.kind != _ASKS and not self._is_helper(one))
        ]

    def _is_helper(self, relation: Relation) -> bool:
        if relation.kind != _CALLS:
            return False
        query = (  # without the tests: what has many of them is no helper for that
            "SELECT COUNT(DISTINCT c.caller_id) FROM calls c JOIN symbols s ON s.id = c.caller_id"
            " JOIN files f ON f.id = s.file_id WHERE c.target_id = ? AND NOT f.is_test"
        )
        return self._db.execute(query, (relation.other,)).fetchone()[0] >= MANY

    def _resolved(self, symbol: int, direction: Direction) -> list[Relation]:
        found: dict[Relation, None] = {}
        for kind, certain, source, target, text, rest in self._edges:
            own, other = (source, target) if direction == "out" else (target, source)
            rows = self._db.execute(
                f"SELECT DISTINCT {other}, {text} {rest}"
                f" WHERE {own} = ? AND {other} IS NOT NULL ORDER BY 1, 2",
                (symbol,),
            )
            certainty = Certainty.CERTAIN if certain else Certainty.POSSIBLE
            for end, written in rows:
                if end != symbol:
                    found[Relation(kind, certainty, end, written or "")] = None
        if self._linked:
            own = "a.symbol_id" if direction == "out" else "COALESCE(e.handler_id, e.symbol_id)"
            for source, target, status, asked, reason in self._db.execute(
                f"{_REQUESTS} WHERE {own} = ? ORDER BY a.start_line, a.id, o.position", (symbol,)
            ):
                end = target if direction == "out" else source
                asked = asked.strip()
                if target is None:
                    asked = f"{asked or 'a path that is not known'} (no endpoint: {reason})"
                    end = None
                sure = status == "matched" or target is None
                certainty = Certainty.CERTAIN if sure else Certainty.POSSIBLE
                found[Relation(_ASKS, certainty, end, asked)] = None
        return list(found)

    def at(self, path: str, start: int, end: int) -> list[int]:
        """The definitions that lines show: those that lie in them, and the innermost one around
        each line. Of a class that holds data its fields show the class too."""
        rows = self._db.execute(
            "SELECT s.id, s.start_line, s.end_line FROM symbols s JOIN files f ON f.id = s.file_id"
            " WHERE f.path = ? AND s.kind != 'module' AND s.start_line <= ? AND s.end_line >= ?"
            " ORDER BY s.end_line - s.start_line, s.id",
            (path, end, start),
        ).fetchall()
        found = {one for one, first, last in rows if start <= first and last <= end}
        for line in range(start, end + 1):
            around = next((one for one, first, last in rows if first <= line <= last), None)
            if around is not None:
                found.add(around)
        found |= {one for one, _, _ in rows if self._is_data(one)}
        return sorted(found)

    def _is_data(self, symbol: int) -> bool:
        return self._adapters and (
            self._db.execute(
                "SELECT 1 FROM data_access WHERE entity_id = ? OR store_id = ? LIMIT 1",
                (symbol, symbol),
            ).fetchone()
            is not None
        )

    def between(
        self, before: Sequence[int], after: Collection[int]
    ) -> tuple[Relation, Direction] | None:
        """The surest edge between two places, whichever way it points; None without one."""
        best: tuple[Relation, Direction] | None = None
        for symbol in before:
            for direction in ("out", "in"):
                for relation in self._resolved(symbol, direction):
                    if relation.other not in after:
                        continue
                    if relation.certainty is Certainty.CERTAIN:
                        return relation, direction
                    best = best or (relation, direction)
        return best
