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


@dataclass(frozen=True, slots=True)
class Link:
    """Where an edge (a base, a dependency) ended: a symbol, an outside name or nowhere."""

    resolution: str
    target: str | None  # `path::qualname` of the symbol it leads to
    location: str | None  # `path:start-end` of that symbol
    external: str | None  # the name outside the repository

    @property
    def text(self) -> str:
        if self.target is not None:
            return f"-> {self.target}  {self.location}"
        if self.external is not None:
            return f"-> {self.external}  ({self.resolution})"
        if self.resolution != "builtin":
            return f"-> not resolved ({self.resolution})"
        return "-> builtin"


@dataclass(frozen=True, slots=True)
class BaseInfo:
    base: str
    link: Link


@dataclass(frozen=True, slots=True)
class RouteInfo:
    method: str
    path: str
    handler: str | None
    line: int
    own: bool  # the symbol is the endpoint itself, not a function that declares it


@dataclass(frozen=True, slots=True)
class DependencyInfo:
    kind: str
    via: str
    target: str | None
    line: int
    link: Link


@dataclass(frozen=True, slots=True)
class SymbolDetails:
    """Everything the graph says about one symbol (what `rag symbol` writes, as data)."""

    symbol: SymbolInfo
    bases: tuple[BaseInfo, ...]
    subclasses: tuple[SymbolInfo, ...]
    routes: tuple[RouteInfo, ...]
    dependencies: tuple[DependencyInfo, ...]
    stands_for: tuple[DependencyInfo, ...]  # of an alias: the dependencies it stands for
    callee_count: int
    caller_count: int


def describe(connection: sqlite3.Connection, symbol: SymbolInfo) -> SymbolDetails:
    bases = connection.execute(
        "SELECT base, resolution, target_id, external FROM inherits WHERE class_id = ?"
        " ORDER BY position",
        (symbol.id,),
    ).fetchall()
    routes = connection.execute(
        "SELECT method, path, handler, line, own FROM routes WHERE symbol_id = ? ORDER BY line",
        (symbol.id,),
    ).fetchall()
    depends = connection.execute(
        "SELECT kind, via, target, line, resolution, target_id, external FROM depends"
        " WHERE owner_id = ? ORDER BY line, id",
        (symbol.id,),
    ).fetchall()
    stands_for: list = []
    if symbol.kind == "alias":
        # The dependencies of an alias sit in the module code of its file, on its own lines.
        stands_for = connection.execute(
            "SELECT d.kind, d.via, d.target, d.line, d.resolution, d.target_id, d.external"
            " FROM depends d JOIN symbols m ON m.id = d.owner_id"
            " WHERE m.kind = 'module' AND m.file_id = (SELECT file_id FROM symbols WHERE id = ?)"
            " AND d.via = 'annotated' AND d.line BETWEEN ? AND ? ORDER BY d.line, d.id",
            (symbol.id, symbol.start_line, symbol.end_line),
        ).fetchall()
    made = connection.execute("SELECT COUNT(*) FROM calls WHERE caller_id = ?", (symbol.id,))
    taken = connection.execute("SELECT COUNT(*) FROM calls WHERE target_id = ?", (symbol.id,))

    def dependency(row: tuple) -> DependencyInfo:
        kind, via, target, line, resolution, target_id, external = row
        return DependencyInfo(
            kind, via, target, line, _link(connection, resolution, target_id, external)
        )

    return SymbolDetails(
        symbol=symbol,
        bases=tuple(
            BaseInfo(base, _link(connection, resolution, target_id, external))
            for base, resolution, target_id, external in bases
        ),
        subclasses=tuple(subclasses(connection, symbol)),
        routes=tuple(RouteInfo(m, p, h, line, bool(own)) for m, p, h, line, own in routes),
        dependencies=tuple(dependency(row) for row in depends),
        stands_for=tuple(dependency(row) for row in stands_for),
        callee_count=made.fetchone()[0],
        caller_count=taken.fetchone()[0],
    )


def _describe_symbol(connection: sqlite3.Connection, symbol: SymbolInfo, limit: int) -> list[str]:
    details = describe(connection, symbol)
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
    if details.bases:
        lines.append("  bases:")
        for base in details.bases:
            lines.append(f"    {base.base}  {base.link.text}")
    if details.subclasses:
        lines.append(f"  subclasses ({len(details.subclasses)}):")
        lines += _limited(
            [f"    {child.label}  {child.location}" for child in details.subclasses], limit
        )
    if details.routes:
        lines.append("  routes:")
        for route in details.routes:
            kind = "endpoint" if route.own else f"declared in it, handler {route.handler}"
            lines.append(f"    {route.method} {route.path}  line {route.line}  ({kind})")
    if details.dependencies:
        lines.append("  dependencies:")
        for item in details.dependencies:
            shown = item.target if item.target is not None else "(none)"
            lines.append(
                f"    {item.kind} {shown}  [{item.via}]  line {item.line}  {item.link.text}"
            )
    if details.stands_for:
        lines.append("  stands for:")
        for item in details.stands_for:
            shown = item.target if item.target is not None else "(none)"
            lines.append(f"    {item.kind} {shown}  line {item.line}  {item.link.text}")
    lines.append(
        f"  calls {details.callee_count} callees; called from {details.caller_count} places"
        " (resolved; see `rag callees` and `rag callers`)"
    )
    return lines


def _link(
    connection: sqlite3.Connection, resolution: str, target_id: int | None, external: str | None
) -> Link:
    """How an edge ended: the symbol it leads to, the outside name, or why it leads nowhere."""
    if target_id is not None:
        row = connection.execute(
            "SELECT f.path, s.qualname, s.start_line, s.end_line FROM symbols s"
            " JOIN files f ON f.id = s.file_id WHERE s.id = ?",
            (target_id,),
        ).fetchone()
        return Link(resolution, f"{row[0]}::{row[1]}", f"{row[0]}:{row[2]}-{row[3]}", external)
    return Link(resolution, None, None, external)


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
