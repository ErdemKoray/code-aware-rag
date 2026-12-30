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
"""

import sqlite3
from dataclasses import dataclass

from coderag.graph.query import _SYMBOL_COLUMNS, _SYMBOL_FROM, SymbolInfo, _symbol

RELATIONS = ("class", "dependency", "callee", "caller")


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
        row = connection.execute(
            f"SELECT {_SYMBOL_COLUMNS} {_SYMBOL_FROM}"
            " WHERE f.path = ? AND s.qualname = ? AND s.kind != 'module' ORDER BY s.start_line",
            (path, qualified_name),
        ).fetchone()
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


def _callees_of(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Related]:
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id FROM calls c"
        " JOIN symbols s ON s.id = c.target_id JOIN files f ON f.id = s.file_id"
        " WHERE c.caller_id = ? AND c.target_id IS NOT NULL ORDER BY c.id",
        (symbol.id,),
    ).fetchall()
    return _with_chunk(rows, "callee")


def _callers_of(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Related]:
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, s.chunk_id FROM calls c"
        " JOIN symbols s ON s.id = c.caller_id JOIN files f ON f.id = s.file_id"
        " WHERE c.target_id = ? ORDER BY f.is_test, f.path, s.start_line, c.id",
        (symbol.id,),
    ).fetchall()
    return _with_chunk(rows, "caller")


def related_symbols(
    connection: sqlite3.Connection, symbol: SymbolInfo, relations: tuple[str, ...] = RELATIONS
) -> dict[str, list[Related]]:
    """The symbols near `symbol`, per relation, each symbol once and never the symbol itself."""
    finders = {
        "class": _class_of,
        "dependency": _dependencies_of,
        "callee": _callees_of,
        "caller": _callers_of,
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
