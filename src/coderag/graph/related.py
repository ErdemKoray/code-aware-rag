"""The symbols near a symbol in the graph, for the context of a search result (S14).

Four relations, each a way a chunk helps to read another one:

- `class`: a method belongs to a class, and the header of the class says what it is;
- `dependency`: what an endpoint (or any function) asks for with `Depends` or `Security`;
- `callee`: what the symbol calls, in the order of the calls;
- `caller`: who calls the symbol, source files before test files.

Only edges the graph resolved to a symbol of the repository count (`calls.target_id`,
`depends.target_id`); a call that could not be tied to a definition is not guessed at. Every
list is in a fixed order (the order of the facts in the graph, then path and line), so the same
graph gives the same answer. A symbol appears once, under the first relation that names it.

For the files of an adapter that builds on the basic reader (S28) there are two sets of calls, and
`Links` says which is followed: those tied by name, those the adapter resolved, or the resolved ones
with the functions that send a request, and the hooks, first.
"""

import sqlite3
from dataclasses import dataclass, replace
from functools import partial
from typing import Literal, get_args

from coderag.graph.query import _SYMBOL_COLUMNS, _SYMBOL_FROM, SymbolInfo, _symbol
from coderag.graph.schema import has_table

RELATIONS = ("class", "dependency", "callee", "caller")
Links = Literal["names", "resolved", "requests"]
LINKS: tuple[Links, ...] = get_args(Links)


@dataclass(frozen=True, slots=True)
class Related:
    symbol: SymbolInfo
    relation: str  # one of RELATIONS
    chunk_id: str | None  # the chunk of the symbol, if it has one


def symbol_of_chunk(
    connection: sqlite3.Connection, chunk_id: str, path: str, qualified_name: str | None
) -> SymbolInfo | None:
    """The symbol a chunk belongs to: by chunk id, else by path and qualified name.

    A module chunk, or the code between the methods of a class, has no symbol of its own.
    """
    row = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS} {_SYMBOL_FROM} WHERE s.chunk_id = ?", (chunk_id,)
    ).fetchone()
    if row is None and qualified_name:
        rows = connection.execute(
            f"SELECT {_SYMBOL_COLUMNS} {_SYMBOL_FROM}"
            " WHERE f.path = ? AND s.qualname = ? AND s.kind != 'module' ORDER BY s.start_line",
            (path, qualified_name),
        ).fetchall()
        # A function that only stands in a chunk is not what the chunk is named after.
        row = next((row for row in rows if _held_in(connection, row[0]) is None), None)
    return _symbol(row) if row is not None else None


def _with_chunk(rows: list[tuple], relation: str) -> list[Related]:
    return [Related(_symbol(row[:11]), relation, row[11]) for row in rows]


def _class_of(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Related]:
    if symbol.kind != "method" or "." not in symbol.qualname:
        return []
    owner = symbol.qualname.rsplit(".", 1)[0]
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id {_SYMBOL_FROM}"
        " WHERE f.path = ? AND s.qualname = ?"
        " AND s.kind IN ('class', 'interface', 'struct', 'enum')",
        (symbol.path, owner),
    ).fetchall()
    return _with_chunk(rows, "class")


def _dependencies_of(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Related]:
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id FROM depends d"
        " JOIN symbols s ON s.id = d.target_id JOIN files f ON f.id = s.file_id"
        " WHERE d.owner_id = ? AND d.target_id IS NOT NULL ORDER BY d.line, d.id",
        (symbol.id,),
    ).fetchall()
    return _with_chunk(rows, "dependency")


def _held_in(connection: sqlite3.Connection, symbol_id: int) -> str | None:
    """The chunk a symbol without one of its own stands in."""
    if not has_table(connection, "held_in"):
        return None
    query = "SELECT chunk_id FROM held_in WHERE symbol_id = ?"
    row = connection.execute(query, (symbol_id,)).fetchone()
    return row[0] if row is not None else None


def _is_named(connection: sqlite3.Connection, symbol: SymbolInfo) -> bool:
    """Whether the file of the symbol has calls of both kinds."""
    if not has_table(connection, "named_files"):
        return False
    query = "SELECT 1 FROM named_files n JOIN symbols s ON s.file_id = n.file_id WHERE s.id = ?"
    return connection.execute(query, (symbol.id,)).fetchone() is not None


def _shown(connection: sqlite3.Connection, found: list[Related]) -> list[Related]:
    """The same, with the chunk around it for a function that has none of its own."""
    return [
        item
        if item.chunk_id is not None
        else replace(item, chunk_id=_held_in(connection, item.symbol.id))
        for item in found
    ]


# What sends a request comes first, then the other hooks (one that sets the title of the page must
# not stand before the one that sends the form), then the rest.
_ASKS_FIRST = (
    "CASE WHEN EXISTS (SELECT 1 FROM api_calls a WHERE a.symbol_id = s.id) THEN 0"
    " WHEN EXISTS (SELECT 1 FROM ui_units u WHERE u.symbol_id = s.id AND u.role = 'hook') THEN 1"
    " ELSE 2 END, "
)


def _edges(connection: sqlite3.Connection, table: str) -> str:
    """The resolved calls of a table. Behind a call the adapter resolved to a method of an
    interface come the methods that can really run (S29)."""
    edges = f"SELECT id, caller_id, target_id, -1 AS position FROM {table}"
    if table == "calls" and has_table(connection, "call_candidates"):
        edges += (
            " UNION ALL SELECT c.id, c.caller_id, o.target_id, o.position"
            " FROM call_candidates o JOIN calls c ON c.id = o.call_id"
        )
    return f"({edges})"


def _callees_of(
    connection: sqlite3.Connection, symbol: SymbolInfo, links: Links = "names"
) -> list[Related]:
    named = _is_named(connection, symbol)
    table = "name_calls" if named and links == "names" else "calls"
    first = _ASKS_FIRST if named and links == "requests" else ""
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id FROM {_edges(connection, table)} c"
        " JOIN symbols s ON s.id = c.target_id JOIN files f ON f.id = s.file_id"
        f" WHERE c.caller_id = ? AND c.target_id IS NOT NULL ORDER BY {first}c.id, c.position",
        (symbol.id,),
    ).fetchall()
    return _shown(connection, _with_chunk(rows, "callee"))


def _callers_of(
    connection: sqlite3.Connection, symbol: SymbolInfo, links: Links = "names"
) -> list[Related]:
    table = "name_calls" if links == "names" and _is_named(connection, symbol) else "calls"
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id FROM {_edges(connection, table)} c"
        " JOIN symbols s ON s.id = c.caller_id JOIN files f ON f.id = s.file_id"
        " WHERE c.target_id = ? ORDER BY f.is_test, f.path, s.start_line, c.id, c.position",
        (symbol.id,),
    ).fetchall()
    return _shown(connection, _with_chunk(rows, "caller"))


def related_symbols(
    connection: sqlite3.Connection,
    symbol: SymbolInfo,
    relations: tuple[str, ...] = RELATIONS,
    links: Links = "names",
) -> dict[str, list[Related]]:
    """The symbols near `symbol`, per relation, each symbol once and never the symbol itself."""
    finders = {
        "class": _class_of,
        "dependency": _dependencies_of,
        "callee": partial(_callees_of, links=links),
        "caller": partial(_callers_of, links=links),
    }
    seen = {symbol.id}
    found: dict[str, list[Related]] = {}
    for relation in relations:
        kept = []
        for item in finders[relation](connection, symbol):
            if item.symbol.id not in seen:
                seen.add(item.symbol.id)
                kept.append(item)
        found[relation] = kept
    return found
