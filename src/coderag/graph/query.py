"""Questions to the symbol graph, and how the answers are written (decision D13).

A symbol is named by a bare name (`add_api_route`), a qualified name (`APIRouter.add_api_route`)
or a path and qualified name (`fastapi/routing.py::APIRouter`). Several symbols can share a
name; every match is answered. Edges whose target could not be found are shown with the reason
and, for callers, also as "by name only" candidates, clearly apart from the resolved ones.
"""

import json
import sqlite3
from dataclasses import dataclass

_SYMBOL_COLUMNS = (
    "s.id, f.path, s.qualname, s.name, s.kind, s.start_line, s.end_line, s.signature,"
    " s.docstring, s.decorators, f.is_test"
)
_SYMBOL_FROM = "FROM symbols s JOIN files f ON f.id = s.file_id"
_OUTSIDE = ("builtin", "stdlib", "external")
_MAX_SIGNATURE = 160  # longer signatures are cut when shown (FastAPI.__init__ has 2.6 KB)


@dataclass(frozen=True, slots=True)
class SymbolInfo:
    id: int
    path: str
    qualname: str
    name: str
    kind: str
    start_line: int
    end_line: int
    signature: str | None
    docstring: str | None
    decorators: tuple[str, ...]
    is_test: bool

    @property
    def label(self) -> str:
        return f"{self.path}::{self.qualname}"

    @property
    def location(self) -> str:
        return f"{self.path}:{self.start_line}-{self.end_line}"


def _symbol(row: tuple) -> SymbolInfo:
    (id_, path, qualname, name, kind, start, end, signature, docstring, decorators, is_test) = row
    return SymbolInfo(
        id_, path, qualname, name, kind, start, end, signature, docstring,
        tuple(json.loads(decorators)), bool(is_test),
    )  # fmt: skip


def find_symbols(connection: sqlite3.Connection, query: str) -> list[SymbolInfo]:
    """The symbols a name, a qualified name or `path::qualname` stands for, source files first.

    A bare name matches the last part of the qualified name; a dotted name matches the whole
    qualified name, else its end (`Inner.f` finds `Outer.Inner.f`). The `<module>` symbols are
    only found as `path::<module>`.
    """
    query = query.strip()
    if "::" in query:
        path, _, qualname = query.partition("::")
        where, args = "f.path = ? AND s.qualname = ?", (path, qualname)
    elif "." in query:
        where = (
            "s.kind != 'module'"
            " AND (s.qualname = ? OR substr(s.qualname, -length(?) - 1) = '.' || ?)"
        )
        args = (query, query, query)
    else:
        where, args = "s.kind != 'module' AND s.name = ?", (query,)
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS} {_SYMBOL_FROM} WHERE {where}"
        " ORDER BY f.is_test, f.path, s.start_line",
        args,
    ).fetchall()
    return [_symbol(row) for row in rows]


@dataclass(frozen=True, slots=True)
class Edge:
    """A call seen from one end: the symbol at the other end and the callee as written."""

    symbol: SymbolInfo | None
    text: str
    resolution: str
    external: str | None = None


def callers(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Edge]:
    """The calls whose target is the symbol (resolved only)."""
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, c.callee, c.resolution FROM calls c"
        " JOIN symbols s ON s.id = c.caller_id JOIN files f ON f.id = s.file_id"
        " WHERE c.target_id = ? ORDER BY f.is_test, f.path, s.start_line, c.callee",
        (symbol.id,),
    ).fetchall()
    return [Edge(_symbol(row[:11]), row[11], row[12]) for row in rows]


def callers_by_name(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Edge]:
    """Calls with no target whose callee ends in the symbol's name: candidates, not facts."""
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS}, c.callee, c.resolution FROM calls c"
        " JOIN symbols s ON s.id = c.caller_id JOIN files f ON f.id = s.file_id"
        " WHERE c.target_id IS NULL AND c.resolution NOT IN ('builtin', 'stdlib', 'external')"
        " AND (c.callee = ? OR substr(c.callee, -length(?) - 1) = '.' || ?)"
        " ORDER BY f.is_test, f.path, s.start_line, c.callee",
        (symbol.name, symbol.name, symbol.name),
    ).fetchall()
    return [Edge(_symbol(row[:11]), row[11], row[12]) for row in rows]


def callees(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[Edge]:
    """What the symbol calls, with what each call was resolved to."""
    rows = connection.execute(
        "SELECT t.id, tf.path, t.qualname, t.name, t.kind, t.start_line, t.end_line, t.signature,"
        " t.docstring, t.decorators, tf.is_test, c.callee, c.resolution, c.external FROM calls c"
        " LEFT JOIN symbols t ON t.id = c.target_id LEFT JOIN files tf ON tf.id = t.file_id"
        " WHERE c.caller_id = ? ORDER BY c.id",
        (symbol.id,),
    ).fetchall()
    return [
        Edge(_symbol(row[:11]) if row[0] is not None else None, row[11], row[12], row[13])
        for row in rows
    ]


def subclasses(connection: sqlite3.Connection, symbol: SymbolInfo) -> list[SymbolInfo]:
    rows = connection.execute(
        f"SELECT {_SYMBOL_COLUMNS} FROM inherits i JOIN symbols s ON s.id = i.class_id"
        " JOIN files f ON f.id = s.file_id WHERE i.target_id = ?"
        " ORDER BY f.is_test, f.path, s.start_line",
        (symbol.id,),
    ).fetchall()
    return [_symbol(row) for row in rows]


# --- writing the answers ------------------------------------------------------------------------


def _limited(lines: list[str], limit: int) -> list[str]:
    if limit <= 0 or len(lines) <= limit:
        return lines
    return [*lines[:limit], f"    ... {len(lines) - limit} more (--limit 0 shows all)"]


def _first_line(text: str | None) -> str:
    return text.strip().split("\n")[0] if text else ""


def _describe_symbol(connection: sqlite3.Connection, symbol: SymbolInfo, limit: int) -> list[str]:
    lines = [f"{symbol.label}  [{symbol.kind}]  {symbol.location}"]
    if symbol.signature:
        shown = symbol.signature
        if len(shown) > _MAX_SIGNATURE:
            shown = shown[: _MAX_SIGNATURE - 3] + "..."
        lines.append(f"  signature: {shown}")
    if symbol.decorators:
        lines.append("  decorators: " + ", ".join(f"@{d}" for d in symbol.decorators))
    if symbol.docstring:
        lines.append(f"  docstring: {_first_line(symbol.docstring)}")
    bases = connection.execute(
        "SELECT base, resolution, target_id, external FROM inherits WHERE class_id = ?"
        " ORDER BY position",
        (symbol.id,),
    ).fetchall()
    if bases:
        lines.append("  bases:")
        for base, resolution, target_id, external in bases:
            lines.append(f"    {base}  {_where(connection, resolution, target_id, external)}")
    children = subclasses(connection, symbol)
    if children:
        lines.append(f"  subclasses ({len(children)}):")
        lines += _limited([f"    {child.label}  {child.location}" for child in children], limit)
    routes = connection.execute(
        "SELECT method, path, handler, line, own FROM routes WHERE symbol_id = ? ORDER BY line",
        (symbol.id,),
    ).fetchall()
    if routes:
        lines.append("  routes:")
        for method, path, handler, line, own in routes:
            kind = "endpoint" if own else f"declared in it, handler {handler}"
            lines.append(f"    {method} {path}  line {line}  ({kind})")
    depends = connection.execute(
        "SELECT kind, via, target, line, resolution, target_id, external FROM depends"
        " WHERE owner_id = ? ORDER BY line, id",
        (symbol.id,),
    ).fetchall()
    if depends:
        lines.append("  dependencies:")
        for kind, via, target, line, resolution, target_id, external in depends:
            shown = target if target is not None else "(none)"
            place = _where(connection, resolution, target_id, external)
            lines.append(f"    {kind} {shown}  [{via}]  line {line}  {place}")
    if symbol.kind == "alias":
        # The dependencies of an alias sit in the module code of its file, on its own lines.
        stands_for = connection.execute(
            "SELECT d.kind, d.via, d.target, d.line, d.resolution, d.target_id, d.external"
            " FROM depends d JOIN symbols m ON m.id = d.owner_id"
            " WHERE m.kind = 'module' AND m.file_id = (SELECT file_id FROM symbols WHERE id = ?)"
            " AND d.via = 'annotated' AND d.line BETWEEN ? AND ? ORDER BY d.line, d.id",
            (symbol.id, symbol.start_line, symbol.end_line),
        ).fetchall()
        if stands_for:
            lines.append("  stands for:")
            for kind, _, target, line, resolution, target_id, external in stands_for:
                place = _where(connection, resolution, target_id, external)
                lines.append(
                    f"    {kind} {target if target is not None else '(none)'}  line {line}  {place}"
                )
    made = connection.execute("SELECT COUNT(*) FROM calls WHERE caller_id = ?", (symbol.id,))
    taken = connection.execute("SELECT COUNT(*) FROM calls WHERE target_id = ?", (symbol.id,))
    lines.append(
        f"  calls {made.fetchone()[0]} callees; called from {taken.fetchone()[0]} places"
        " (resolved; see `rag callees` and `rag callers`)"
    )
    return lines


def _where(
    connection: sqlite3.Connection, resolution: str, target_id: int | None, external: str | None
) -> str:
    """How an edge ended: the symbol it leads to, the outside name, or why it leads nowhere."""
    if target_id is not None:
        row = connection.execute(
            "SELECT f.path, s.qualname, s.start_line, s.end_line FROM symbols s"
            " JOIN files f ON f.id = s.file_id WHERE s.id = ?",
            (target_id,),
        ).fetchone()
        return f"-> {row[0]}::{row[1]}  {row[0]}:{row[2]}-{row[3]}"
    if external is not None:
        return f"-> {external}  ({resolution})"
    return f"-> not resolved ({resolution})" if resolution != "builtin" else "-> builtin"


def format_symbol(connection: sqlite3.Connection, query: str, limit: int = 50) -> str | None:
    """Everything the graph says about the symbols a query names; None when there are none."""
    found = find_symbols(connection, query)
    if not found:
        return None
    blocks = [f"{len(found)} match{'es' if len(found) != 1 else ''} for {query!r}"]
    for symbol in found:
        blocks.append("\n".join(_describe_symbol(connection, symbol, limit)))
    return "\n\n".join(blocks)


def _edge_line(edge: Edge) -> str:
    assert edge.symbol is not None
    return (
        f"    {edge.symbol.label}  [{edge.symbol.kind}]  {edge.symbol.location}  as `{edge.text}`"
    )


def format_callers(connection: sqlite3.Connection, query: str, limit: int = 50) -> str | None:
    found = find_symbols(connection, query)
    if not found:
        return None
    blocks = []
    for symbol in found:
        resolved = callers(connection, symbol)
        by_name = callers_by_name(connection, symbol)
        lines = [f"{symbol.label}  [{symbol.kind}]  {symbol.location}"]
        lines.append(f"  called from {len(resolved)} places (resolved):")
        lines += _limited([_edge_line(edge) for edge in resolved], limit) or ["    none"]
        lines.append(
            f"  by name only, {len(by_name)} (target not resolved: they may or may not be this "
            "symbol):"
        )
        lines += _limited(
            [f"{_edge_line(edge)}  ({edge.resolution})" for edge in by_name], limit
        ) or ["    none"]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def format_callees(connection: sqlite3.Connection, query: str, limit: int = 50) -> str | None:
    found = find_symbols(connection, query)
    if not found:
        return None
    blocks = []
    for symbol in found:
        edges = callees(connection, symbol)
        groups = [
            ("in the repository", [e for e in edges if e.symbol is not None]),
            ("standard library", [e for e in edges if e.resolution == "stdlib"]),
            ("other libraries", [e for e in edges if e.resolution == "external"]),
            ("builtins", [e for e in edges if e.resolution == "builtin"]),
            (
                "not resolved",
                [e for e in edges if e.symbol is None and e.resolution not in _OUTSIDE],
            ),
        ]
        lines = [
            f"{symbol.label}  [{symbol.kind}]  {symbol.location}",
            f"  calls {len(edges)} callees:",
        ]
        for title, group in groups:
            if not group:
                continue
            lines.append(f"  {title} ({len(group)}):")
            shown = []
            for edge in group:
                if edge.symbol is not None:
                    shown.append(
                        f"    `{edge.text}` -> {edge.symbol.label}  {edge.symbol.location}"
                    )
                elif edge.external is not None:
                    shown.append(f"    `{edge.text}` -> {edge.external}")
                elif edge.resolution in _OUTSIDE:
                    shown.append(f"    `{edge.text}`")
                else:
                    shown.append(f"    `{edge.text}`  ({edge.resolution})")
            lines += _limited(shown, limit)
        if not edges:
            lines.append("    none")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
