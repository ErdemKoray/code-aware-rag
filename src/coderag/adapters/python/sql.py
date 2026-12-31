"""The `sql` extractor of Python: the tables used by SQL that is written as text (S30).

A text is a string, an f-string, a sum of them, `"..." % x`, `"...".format(x)` or
`" ".join([...])`. What the code fills in is a gap; the name of a table in a gap is looked up when
the project is linked: a constant, an attribute, the items of a loop, or what a function is given by
its callers in the same file. A name that cannot be told leaves the record open (`computed`).

Which function gets the text is not asked, so it does not matter whether that is a driver, a helper
of the project or `text()` of SQLAlchemy. Queries that an ORM builds are not found.
"""

import ast
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from coderag.adapters.contract import Extraction
from coderag.adapters.python.evaluate import Evaluator
from coderag.adapters.python.expressions import (
    OTHER,
    Loop,
    Name,
    Scope,
    ScopeKind,
    Site,
    expression,
    pattern,
    read_values,
    summands,
)
from coderag.adapters.python.link import PythonLinker
from coderag.adapters.python.syntax import PythonFile
from coderag.adapters.records import Concept, Confidence, DataAccess, Fact, Location
from coderag.adapters.sql import (
    COMPUTED,
    LIKELY,
    VIA,
    Gap,
    Part,
    Piece,
    SqlText,
    TableUse,
    read_sql,
    table_name,
    tables_of,
    unescaped,
)

NAME = "sql"
# A file without any of these has no SQL.
_SIGNS = re.compile(
    rb"\b(?:select|insert|update|delete|merge|replace|truncate|join)[\s\\]", re.IGNORECASE
)
_PERCENT = re.compile(r"%(?:\((?P<name>\w+)\))?[sdr]")
_BRACES = re.compile(r"\{(?P<name>\w*)(?:[!:][^{}]*)?\}")
# Functions around the name of a table that is put into a text.
_AROUND = frozenset({"AsIs", "Identifier", "SQL", "quote_ident", "quoted_name"})

Loops = tuple[Loop, ...]
Cut = tuple[list[Part], list[ast.expr]]  # the parts of a text, and the expressions in its gaps


@dataclass(frozen=True, slots=True)
class TableSite:
    """A table that a text names, and where the text stands."""

    scope: int
    loops: Loops
    use: TableUse


@dataclass(frozen=True, slots=True)
class SqlNotes:
    tables: tuple[TableSite, ...]
    sites: tuple[Site, ...] = ()  # calls of the functions that are told the name of a table


# --- texts ----------------------------------------------------------------------------------------


class _Texts:
    """The texts in the expressions of a file."""

    def __init__(self, file: PythonFile) -> None:
        self._root = file.root
        self.found: list[tuple[int, Loops, SqlText]] = []  # with the scope a text stands in

    def look(self, node: ast.expr, scope: int, loops: Loops) -> None:
        stack: list[tuple[ast.AST, Loops]] = [(node, loops)]
        while stack:
            one, around = stack.pop()
            cut = self._cut(one) if _is_likely(one) else None
            if cut is not None:
                parts, inner = cut
                self.found.append((scope, around, read_sql(parts)))
                stack += ((gap, around) for gap in inner)
                continue
            for part in getattr(one, "generators", ()):  # of a comprehension
                stack.append((part, around))
                around = (*around, Loop(pattern(part.target), expression(part.iter)))
            children = summands(one) if _is_sum(one) else ast.iter_child_nodes(one)
            stack += ((child, around) for child in children if not hasattr(child, "ifs"))

    def _cut(self, node: ast.AST) -> Cut | None:
        """The parts of a text; None when an expression is something else."""
        match node:
            case ast.Constant(value=str()) | ast.JoinedStr():
                return self._written(node)
            case ast.BinOp(op=ast.Add()):
                return self._joined(summands(node))
            case ast.BinOp(op=ast.Mod(), left=template, right=given):
                cut = self._cut(template)
                return cut and _filled(cut, _PERCENT, _given_by_percent(given))
            case ast.Call(func=ast.Attribute(value=of, attr="format"), args=args, keywords=named):
                if isinstance(of, ast.Call) and of.args:  # sql.SQL("...").format(...)
                    of = of.args[0]
                cut = self._cut(of)
                words = {word.arg: word.value for word in named if word.arg}
                return cut and _filled(cut, _BRACES, _Given(args, words))
            case ast.Call(func=ast.Attribute(value=ast.Constant(value=str()), attr="join")):
                items = node.args[0] if node.args else None
                if isinstance(items, ast.List | ast.Tuple):
                    return self._joined(items.elts, " ")
        return None

    def _joined(self, nodes: list[ast.expr], between: str = "") -> Cut | None:
        cuts = [(node, self._cut(node)) for node in nodes]
        if all(cut is None for _, cut in cuts):
            return None
        parts: list[Part] = []
        inner: list[ast.expr] = []
        for node, cut in cuts:
            parts += cut[0] if cut is not None else [_gap(node)]
            inner += cut[1] if cut is not None else [node]
            if between:
                parts.append(Piece(between, node.end_lineno or node.lineno))
        return parts, inner

    def _written(self, node: ast.Constant | ast.JoinedStr) -> Cut:
        """The pieces of a string as they stand in the source: the lines have to be those of the
        file, and a string can be several literals beside each other."""
        values = node.values if isinstance(node, ast.JoinedStr) else []
        gaps = [value.value for value in values if isinstance(value, ast.FormattedValue)]
        found = self._root.descendant_for_point_range(
            (node.lineno - 1, node.col_offset), (node.end_lineno - 1, node.end_col_offset)
        )
        literals = found.children if found.type == "concatenated_string" else [found]
        parts: list[Part] = []
        left = iter(gaps)
        for literal in literals:
            prefix = ""
            for child in literal.children if literal.type == "string" else ():
                text = child.text.decode("utf-8", "replace")
                line = child.start_point.row + 1
                if child.type == "string_start":
                    prefix = text.lower()
                elif child.type == "interpolation":
                    parts.append(_gap(next(left, None), line))
                elif child.type == "string_content":
                    if "f" in prefix:
                        text = text.replace("{{", "{").replace("}}", "}")
                    parts.append(Piece(text if "r" in prefix else unescaped(text), line))
        return parts, gaps


def _is_likely(node: ast.AST) -> bool:
    """Whether an expression is a text that can be SQL."""
    match node:
        case ast.Constant(value=str() as text):
            return LIKELY.search(text) is not None
        case ast.JoinedStr(values=parts):
            return any(isinstance(part, ast.Constant) and _is_likely(part) for part in parts)
        case ast.BinOp(op=ast.Add()):
            return any(map(_is_likely, summands(node)))
        case ast.BinOp(op=ast.Mod(), left=template):
            return _is_likely(template)
        case ast.Call(func=ast.Attribute(value=of, attr="format")):
            if isinstance(of, ast.Call):
                return any(map(_is_likely, of.args[:1]))
            return _is_likely(of)
        case ast.Call(func=ast.Attribute(value=ast.Constant(), attr="join"), args=[items]):
            return isinstance(items, ast.List | ast.Tuple) and any(map(_is_likely, items.elts))
    return False


def _is_sum(node: ast.AST) -> bool:
    return isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)


def _gap(node: ast.expr | None, line: int | None = None) -> Gap:
    if isinstance(node, ast.Call) and node.args:
        name = node.func.attr if isinstance(node.func, ast.Attribute) else None
        name = node.func.id if isinstance(node.func, ast.Name) else name
        if name in _AROUND:
            return _gap(node.args[-1 if name == "Identifier" else 0], line or node.lineno)
    value = OTHER if node is None else expression(node)
    return Gap(value, line or (node.lineno if node is not None else 0))


# --- what is filled in later --------------------------------------------------------------------


class _Given:
    """The arguments of a `.format(...)`: by place, by number and by name."""

    def __init__(self, by_place: list[ast.expr], by_name: dict[str, ast.expr]) -> None:
        self._by_place = by_place
        self._by_name = by_name
        self._next = 0

    def __call__(self, name: str) -> ast.expr | None:
        if name and not name.isdigit():
            return self._by_name.get(name)
        place = int(name) if name else self._next
        self._next += not name
        return self._by_place[place] if place < len(self._by_place) else None


def _given_by_percent(given: ast.expr) -> _Given:
    if isinstance(given, ast.Dict):
        keys = [key.value if isinstance(key, ast.Constant) else None for key in given.keys]
        pairs = zip(keys, given.values, strict=True)
        return _Given([], {key: value for key, value in pairs if isinstance(key, str)})
    return _Given(given.elts if isinstance(given, ast.Tuple) else [given], {})


def _filled(cut: Cut, places: re.Pattern[str], given: Callable[[str], ast.expr | None]) -> Cut:
    """A text with gaps where a value is put into it."""
    parts: list[Part] = []
    inner = list(cut[1])
    for part in cut[0]:
        if isinstance(part, Gap):
            parts.append(part)
            continue
        done, line = 0, part.line
        for place in places.finditer(part.text):
            before = part.text[done : place.start()]
            parts.append(Piece(before, line))
            line += before.count("\n")
            value = given(place["name"] or "")
            parts.append(_gap(value, line))
            inner += [value] if value is not None else []
            done = place.end()
        parts.append(Piece(part.text[done:], line))
    return parts, inner


# --- the extractor --------------------------------------------------------------------------------


class SqlExtractor:
    name = NAME
    version = 1
    capabilities = frozenset({Concept.DATA_ACCESS})

    def extract(self, file: PythonFile) -> Extraction:
        """No facts, only where a table is named: the facts are made when linking."""
        if file.tree is None or _SIGNS.search(file.source) is None:
            return Extraction()
        texts = _Texts(file)
        scopes = read_values(file.tree, None, texts.look).scopes
        functions = [
            (scope if scopes[scope].kind is ScopeKind.FUNCTION else None, text)
            for scope, _, text in texts.found
        ]
        found = [(texts.found[index], use) for index, use in tables_of(functions)]
        tables = [TableSite(scope, loops, use) for (scope, loops, _), use in found]
        if not tables:
            return Extraction()
        tables.sort(key=lambda site: site.use.line)
        told = {name for site in tables if (name := _is_told(site, scopes)) is not None}
        sites: tuple[Site, ...] = ()
        if told:
            sites = read_values(file.tree, lambda call, above: _called(call) in told).sites
        return Extraction(notes=SqlNotes(tuple(tables), sites))

    def link(self, linker: PythonLinker) -> Iterator[Fact]:
        notes: dict[str, SqlNotes] = {
            reading.path: reading.notes[self.name]
            for reading in linker.readings
            if self.name in reading.notes
        }
        if not notes:
            return
        evaluator = linker.evaluator({path: note.sites for path, note in notes.items()})
        for path, note in notes.items():
            for site in note.tables:
                line = site.use.line
                owner = linker.symbol_at(path, line, line).id
                for table in _tables(evaluator, path, site):
                    yield DataAccess(
                        location=Location(path, line, line),
                        framework=self.name,
                        confidence=Confidence.LOW if table is None else Confidence.MEDIUM,
                        owner=owner,
                        derived_from=(owner,),
                        operation=site.use.operation,
                        collection=table,
                        via=VIA,
                        open=COMPUTED if table is None else None,
                    )


def _is_told(site: TableSite, scopes: tuple[Scope, ...]) -> str | None:
    """The function that is given the name of the table, if it is."""
    names = {
        part.value.name
        for part in site.use.name
        if isinstance(part, Gap) and isinstance(part.value, Name)
    }
    scope = scopes[site.scope]
    return scope.name if any(one.name in names for one in scope.parameters) else None


def _called(call: ast.Call) -> str | None:
    match call.func:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
    return None


def _tables(evaluator: Evaluator, path: str, site: TableSite) -> list[str | None]:
    """The tables a name stands for: several in a loop, None when it cannot be told."""
    parts = site.use.name
    if all(isinstance(part, str) for part in parts):
        return ["".join(map(str, parts))]
    found: dict[str | None, None] = {}
    for context in evaluator.contexts(path, site.scope, site.loops):
        values = [
            evaluator.value(part.value, context) if isinstance(part, Gap) else part  # type: ignore[arg-type]
            for part in parts
        ]
        if all(isinstance(value, str) for value in values):
            named = table_name("".join(map(str, values)))
            if named is not None:
                found[named] = None
        else:
            found[None] = None
    return [table for table in found if table is not None] or list(found)
