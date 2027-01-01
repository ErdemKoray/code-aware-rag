"""The `sql` extractor of TypeScript: the tables used by SQL that is written as text (S30).

A text is a string, a template, a sum of them or `[...].join(" ")`. The name of a table in a
`${...}` is looked up when the project is linked: a constant, a field, or the items of a loop,
`for (const table of tables)` and `tables.map((table) => ...)`.

The text of a tagged template (`sql` of postgres.js, `$queryRaw` of Prisma) is read like any other.
Queries that an ORM or a query builder makes are not found.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import islice, product

from tree_sitter import Language, Node, Query

from coderag.adapters.basic.chunks import text_of
from coderag.adapters.contract import Extraction
from coderag.adapters.records import Concept, Fact
from coderag.adapters.sql import (
    LIKELY,
    NAME,
    Gap,
    Part,
    Piece,
    TableUse,
    data_access,
    read_sql,
    table_name,
    tables_of,
    unescaped,
)
from coderag.adapters.typescript.evaluate import Arr, Context, Evaluator, Str, Value
from coderag.adapters.typescript.expressions import Expr, Name
from coderag.adapters.typescript.link import ScriptLinker
from coderag.adapters.typescript.syntax import (
    FUNCTIONS,
    WRAPPED,
    ScriptFile,
    bare,
    is_sum,
    summands,
)
from coderag.parsing.python import capture, line_range

# A file without any of these has no SQL.
_SIGNS = re.compile(
    rb"\b(?:select|insert|update|delete|merge|replace|truncate|join)[\s\\]", re.IGNORECASE
)
_EACH = frozenset({"flatMap", "forEach", "map"})
_MOST_NAMES = 50  # of one place


@dataclass(frozen=True, slots=True)
class TableSite:
    """A table that a text names, and where the text stands."""

    scope: int
    owner: str
    loops: tuple[tuple[str, Expr], ...]  # what loops around it name, with what they go through
    use: TableUse


@cache
def _texts_query(language: Language) -> Query:
    return Query(language, "[(string) (template_string)] @text")


def _whole(node: Node) -> Node:
    """The text that a string is a part of: `"SELECT * FROM " + table`."""
    while (around := node.parent) is not None:
        if around.type in WRAPPED or is_sum(around):
            node = around
        elif around.type == "array" and (call := _joined(around)) is not None:
            node = call
        else:
            break
    return node


def _joined(array: Node) -> Node | None:
    """The call of `[...].join(" ")`."""
    member = array.parent
    if member is None or member.type != "member_expression" or member.parent is None:
        return None
    name = member.child_by_field_name("property")
    is_join = name is not None and text_of(name) == "join"
    return member.parent if is_join and member.parent.type == "call_expression" else None


def _cut(file: ScriptFile, node: Node | None) -> list[Part]:
    """The pieces and gaps of a text."""
    node = bare(node)
    if node is None:
        return []
    line = line_range(node)[0]
    if node.type in ("string", "template_string"):
        parts: list[Part] = []
        for child in node.named_children:
            at = line_range(child)[0]
            if child.type == "template_substitution":
                inner = next((c for c in child.named_children if c.type != "comment"), None)
                parts.append(Gap(file.expr(inner), at))
            else:
                text = text_of(child)
                parts.append(
                    Piece(unescaped(text) if child.type == "escape_sequence" else text, at)
                )
        return parts
    if is_sum(node):
        return [part for one in summands(node) for part in _cut(file, one)]
    if node.type == "call_expression":
        member = node.child_by_field_name("function")
        array = member.child_by_field_name("object") if member is not None else None
        if array is not None and array.type == "array" and _joined(array) is not None:
            items = [item for item in array.named_children if item.type != "comment"]
            return [
                part
                for item in items
                for part in (*_cut(file, item), Piece(" ", item.end_point.row + 1))
            ]
    return [Gap(file.expr(node), line)]


def _loops(file: ScriptFile, node: Node) -> Iterator[tuple[str, Expr]]:
    """The names that the loops around a place give a value, the inner one first."""
    while (around := node.parent) is not None:
        if around.type == "for_in_statement":
            name = around.child_by_field_name("left")
            if name is not None and name.type == "identifier":
                yield text_of(name), file.expr(around.child_by_field_name("right"))
        elif node.type in FUNCTIONS and around.type == "arguments" and around.parent is not None:
            called = around.parent.child_by_field_name("function")
            if called is not None and called.type == "member_expression":
                method = called.child_by_field_name("property")
                name = _first_parameter(node)
                if method is not None and text_of(method) in _EACH and name is not None:
                    yield name, file.expr(called.child_by_field_name("object"))
        node = around


def _first_parameter(function: Node) -> str | None:
    single = function.child_by_field_name("parameter")
    if single is not None:
        return text_of(single)
    held = function.child_by_field_name("parameters")
    first = next((c for c in held.named_children if c.type != "comment"), None) if held else None
    if first is not None and first.type == "required_parameter":
        first = first.child_by_field_name("pattern")
    return text_of(first) if first is not None and first.type == "identifier" else None


class SqlExtractor:
    name = NAME
    version = 1
    capabilities = frozenset({Concept.DATA_ACCESS})

    def extract(self, file: ScriptFile) -> Extraction:
        """No facts, only where a table is named: the facts are made when linking."""
        if _SIGNS.search(file.source) is None:
            return Extraction()
        whole: dict[int, Node] = {}
        for node in capture(_texts_query(file.language), file.root).get("text", ()):
            text = _whole(node)
            if LIKELY.search(unescaped(text_of(text))):
                whole.setdefault(text.id, text)
        texts = sorted(whole.values(), key=lambda node: node.start_byte)
        read = [(file.scope_at(node), read_sql(_cut(file, node))) for node in texts]
        sites = []
        for index, use in tables_of([(scope or None, text) for scope, text in read]):
            node = texts[index]
            is_looked_up = any(isinstance(part, Gap) for part in use.name)
            loops = tuple(_loops(file, node)) if is_looked_up else ()
            owner = file.owner_at(node.start_byte).id
            sites.append(TableSite(read[index][0], owner, loops, use))
        return Extraction(notes=tuple(sites) or None)

    def link(self, linker: ScriptLinker) -> Iterator[Fact]:
        for reading in linker.readings:
            for site in reading.notes.get(self.name, ()):
                for table in _tables(linker.evaluator, reading.path, site):
                    yield data_access(reading.path, site.owner, site.use, table)


def _tables(evaluator: Evaluator, path: str, site: TableSite) -> list[str | None]:
    """The tables a name stands for: several in a loop, None when it cannot be told."""
    if all(isinstance(part, str) for part in site.use.name):
        return ["".join(map(str, site.use.name))]
    context = Context(path, site.scope)
    ways: list[Sequence[str | None]] = [
        _values(evaluator, part, site, context) if isinstance(part, Gap) else [part]
        for part in site.use.name
    ]
    found: dict[str | None, None] = {}
    for parts in islice(product(*ways), _MOST_NAMES):
        if None in parts:
            found[None] = None
        elif (named := table_name("".join(map(str, parts)))) is not None:
            found[named] = None
    return [table for table in found if table is not None] or list(found)


def _values(
    evaluator: Evaluator, gap: Gap, site: TableSite, context: Context
) -> Sequence[str | None]:
    """The texts that can stand in a gap."""
    expr: Expr = gap.value  # type: ignore[assignment]
    through = dict(reversed(site.loops)).get(expr.name) if isinstance(expr, Name) else None
    if through is None:
        return evaluator.each_way(lambda: _text(evaluator.value(expr, context)))
    items = evaluator.value(through, context)
    if not isinstance(items, Arr) or not items.items:
        return [None]
    return [_text(evaluator.value(item, items.context)) for item in items.items]


def _text(value: Value) -> str | None:
    return value.literal if isinstance(value, Str) else None
