"""Cut a file of any language at its definitions (S26).

The rules are those of the Python chunker (`coderag.chunking.chunker`), said once for every
language: a function is a chunk; a type with methods is a header, a chunk per method and the code
between them, any other type is one chunk; what is left at the top of the file is module code.
A definition owns the comments and attributes directly above it. Every line with content is in
exactly one chunk, except a gap that holds nothing but closing brackets.

Which nodes are functions, types and what stands around them is in `adapters.basic.languages`.
"""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from tree_sitter import Node

from coderag.adapters.basic.languages import Grammar, Spec
from coderag.adapters.records import SymbolKind
from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.chunking.split import LineSplitter
from coderag.parsing.python import capture, line_range
from coderag.scan import is_test_path

_FUNCTION_VALUES = frozenset(
    {"arrow_function", "function_expression", "generator_function", "function"}
)
_VARIABLES = frozenset({"lexical_declaration", "variable_declaration"})
_FIELDS = frozenset({"public_field_definition", "field_definition"})
_CLOSERS = re.compile(rb"(?:[\s)}\];,]|\bend\b|\?>)*")
_MAX_SIGNATURE = 1_000
# Nodes that hold statements, members or items one after the other: a cut goes between those.
_BLOCKS = frozenset(
    "program source_file compilation_unit statement_block block compound_statement statement_list "
    "class_body interface_body enum_body object_type declaration_list enum_declaration_list "
    "constructor_body body_statement enum_body_declarations field_declaration_list switch_body "
    "switch_block match_block object array then else do_block".split()
)


@dataclass(slots=True)
class Definition:
    """A function or a type, with the lines it owns."""

    outer: Node  # with what stands around it: `export const f = ...`
    node: Node
    qualname: str
    kind: SymbolKind
    body: Node | None
    first_line: int
    last_line: int
    is_impl: bool = False  # `impl T { }`: holds methods of T and defines nothing itself
    members: list["Definition"] = field(default_factory=list)
    chunk_id: str | None = None
    signature: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = ()


def text_of(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def simple_name(text: str) -> str:
    """A name without type arguments, quotes and the names in front of it."""
    text = re.sub(r"<.*>|\[.*\]", "", text, flags=re.DOTALL) or text
    text = re.split(r"::|\\|\.", text.strip().strip("\"'`"))[-1]
    return re.sub(r"[\s.]+", "_", text.strip(" &*?!"))[:100]


def _before(body: Node) -> Node | None:
    """What stands before a body, comments apart."""
    found = body.prev_named_sibling
    while found is not None and "comment" in found.type:
        found = found.prev_named_sibling
    return found


def sub_units(node: Node) -> list[Node]:
    """The children of a node in front of which it may be cut, for any language."""
    units: list[Node] = []
    is_block = node.type in _BLOCKS or node.parent is None
    for child in node.named_children:
        if "comment" in child.type:
            continue
        if child.type in _BLOCKS:  # its own opening bracket is no place to cut
            units += [inner for inner in child.named_children if "comment" not in inner.type]
        elif is_block or child.start_point.row != child.end_point.row:
            units.append(child)
    return units


class FileUnits:
    """The definitions and the chunks of one parsed file."""

    def __init__(
        self, source: bytes, path: str, root: Node, spec: Spec, grammar: Grammar, max_bytes: int
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_chunk_bytes must be > 0")
        self._source = source
        self._path = path
        self._spec = spec
        self._lines = source.split(b"\n")
        marks = capture(grammar.marks, root)
        self._comments = self._whole_lines(marks.get("comment", []))
        self._leading = self._comments | self._whole_lines(marks.get("attribute", []))
        self._splitter = LineSplitter(root, self._lines, self._leading, max_bytes, sub_units)
        self._has_error = root.has_error
        self._is_test = is_test_path(path)
        self._seen: Counter[tuple[ChunkKind, str | None, str]] = Counter()
        self.chunks: list[Chunk] = []
        self.definitions = self._place(self._find(root, "", False), floor=0)
        self._add_all()

    def _whole_lines(self, nodes: list[Node]) -> frozenset[int]:
        """The lines that hold one of the nodes and nothing else."""
        found: set[int] = set()
        for node in nodes:
            first, last = line_range(node)
            before = self._lines[first - 1][: node.start_point.column]
            row, column = node.end_point
            after = self._lines[row][column:] if row == last - 1 else b""
            if not before.strip() and not after.strip():
                found.update(range(first, last + 1))
        return frozenset(found)

    # --- finding definitions ---------------------------------------------------------------------

    def _find(self, scope: Node, prefix: str, in_type: bool) -> Iterator[Definition]:
        # Not recursive over plain code, so a deep tree does no harm.
        for child in scope.named_children:
            yield from self._look(child, child, prefix, in_type)

    def _look(self, node: Node, outer: Node, prefix: str, in_type: bool) -> Iterator[Definition]:
        spec = self._spec
        if node.type in spec.around:
            yield from self._around(node, outer, prefix, in_type)
        elif node.type in spec.types:
            yield from self._type(node, outer, prefix)
        elif node.type in spec.functions:
            name = self._function_name(node)
            if name is not None:
                yield from self._function(node, node, outer, prefix + name, in_type or "." in name)
        elif node.type in _VARIABLES or node.type in _FIELDS:
            yield from self._variable(node, outer, prefix, in_type)
        elif node.type == "assignment_expression" and spec.language in ("javascript", "typescript"):
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            if left is not None and right is not None and left.type == "member_expression":
                name = simple_name(text_of(left))
                yield from self._value(
                    right, outer, prefix + ("default" if name == "exports" else name), in_type
                )

    def _around(self, node: Node, outer: Node, prefix: str, in_type: bool) -> Iterator[Definition]:
        name = node.child_by_field_name("name")
        inside = (
            f"{prefix}{simple_name(text_of(name))}."
            if name and node.type in (self._spec.named)
            else prefix
        )
        body = node.child_by_field_name("body")
        if body is not None:  # a namespace: what is in it stands alone
            yield from self._find(body, inside, in_type)
            return
        inner = [
            child
            for child in node.named_children
            if child.type not in self._spec.attributes and "comment" not in child.type
        ]
        alone = len(inner) == 1
        for child in inner:
            value = node.child_by_field_name("value")
            if node.type == "export_statement" and value is not None and value.id == child.id:
                yield from self._value(child, outer, f"{prefix}default", in_type)
            else:
                yield from self._look(child, outer if alone else child, inside, in_type)

    def _value(self, node: Node, outer: Node, qualname: str, in_type: bool) -> Iterator[Definition]:
        """A function or a class that is given to a name."""
        if node.type in _FUNCTION_VALUES:
            yield from self._function(node, node, outer, qualname, in_type)
        elif node.type in self._spec.types:
            yield from self._type(node, outer, "", qualname)
        elif node.type == "call_expression" and qualname.rsplit(".", 1)[-1][:1].isupper():
            # const Card = memo(() => ...): a component, or what else is made of one function
            arguments = node.child_by_field_name("arguments")
            for argument in arguments.named_children if arguments is not None else ():
                if argument.type in _FUNCTION_VALUES:
                    yield from self._function(argument, argument, outer, qualname, in_type)
                    return

    def _variable(
        self, node: Node, outer: Node, prefix: str, in_type: bool
    ) -> Iterator[Definition]:
        if node.type in _VARIABLES:
            declared = [c for c in node.named_children if c.type == "variable_declarator"]
            if len(declared) != 1:
                return
            node = declared[0]
        name = node.child_by_field_name("name") or node.child_by_field_name("property")
        value = node.child_by_field_name("value")
        if name is not None and value is not None and "pattern" not in name.type:
            yield from self._value(value, outer, prefix + simple_name(text_of(name)), in_type)

    def _function_name(self, node: Node) -> str | None:
        name = node.child_by_field_name("name")
        if name is None or not name.text:
            if node.type in ("operator_declaration", "conversion_operator_declaration"):
                return "operator"
            return None
        found = simple_name(text_of(name))
        if node.type == "destructor_declaration":
            return f"~{found}"
        receiver = node.child_by_field_name("receiver")
        if receiver is not None:  # Go: func (s *Service) Save()
            declared = next(iter(receiver.named_children), None)
            kind = declared.child_by_field_name("type") if declared is not None else None
            if kind is not None:
                return f"{simple_name(text_of(kind))}.{found}"
        return found

    def _function(
        self, node: Node, held: Node, outer: Node, qualname: str, is_method: bool
    ) -> Iterator[Definition]:
        body = held.child_by_field_name("body")
        if body is None and not self._spec.bodiless:
            return  # declared here and written elsewhere: it stays with what is around it
        kind = SymbolKind.METHOD if is_method else SymbolKind.FUNCTION
        yield Definition(outer, node, qualname, kind, body, *line_range(outer))

    def _type(
        self, node: Node, outer: Node, prefix: str, qualname: str | None = None
    ) -> Iterator[Definition]:
        is_impl = node.type == "impl_item"
        name = node.child_by_field_name("type" if is_impl else "name")
        if qualname is None:
            if name is None or not name.text:
                return
            qualname = prefix + simple_name(text_of(name))
        kind = self._spec.types[node.type]
        if node.type == "type_spec":  # Go
            written = node.child_by_field_name("type")
            if written is not None and written.type == "interface_type":
                kind = SymbolKind.INTERFACE
        body = node.child_by_field_name("body")
        made = Definition(outer, node, qualname, kind, body, *line_range(outer), is_impl)
        if body is not None:
            made.members = list(self._find(body, f"{qualname}.", True))
        yield made

    # --- giving them their lines -----------------------------------------------------------------

    def _place(
        self, found: Iterator[Definition] | list[Definition], floor: int
    ) -> list[Definition]:
        """The definitions that get a chunk, with the comments above them; `floor` is the last
        line that is taken already. One that starts on a taken line stays with what owns it."""
        kept: list[Definition] = []
        for definition in found:
            if definition.first_line <= floor:
                continue
            while definition.first_line - 1 > floor and definition.first_line - 1 in self._leading:
                definition.first_line -= 1
            floor = definition.last_line
            if definition.members:
                definition.members = self._place(definition.members, self._head(definition))
            self._describe(definition)
            kept.append(definition)
        return kept

    def _head(self, definition: Definition) -> int:
        """The last line of what comes before the members of a type."""
        body = definition.body
        assert body is not None
        if (body.text or b"").startswith(b"{"):
            return body.start_point.row + 1
        before = _before(body)
        return before.end_point.row + 1 if before is not None else body.start_point.row

    def _signature(self, definition: Definition) -> str | None:
        """What a definition says before its body, without attributes, on one line."""
        first = definition.outer.start_byte
        waiting = list(reversed(definition.outer.children))
        while waiting:  # the first thing that is not an attribute
            node = waiting.pop()
            if node.type == "modifiers":
                waiting += reversed(node.children)
            elif node.type not in self._spec.attributes and "comment" not in node.type:
                first = node.start_byte
                break
        body, end = definition.body, definition.outer.end_byte
        if body is not None:
            before = _before(body)
            braced = (body.text or b"").startswith(b"{") or before is None
            end = body.start_byte if braced or before is None else before.end_byte
        else:
            brace = self._source.find(b"{", first, end)
            end = brace if brace > first else end
        written = " ".join(self._source[first:end].decode("utf-8", errors="replace").split())
        return re.sub(r"\s*(?:=>|=|;)$", "", written)[:_MAX_SIGNATURE] or None

    def _describe(self, definition: Definition) -> None:
        attributes = self._spec.attributes
        definition.signature = self._signature(definition)

        above = range(definition.first_line, line_range(definition.outer)[0])
        comment = [self._lines[n - 1] for n in above if n in self._comments]
        cleaned = [
            re.sub(r"^\s*(?:///?!?|/\*+!?|\*+/|\*|#+)?\s?|\s*\*+/\s*$", "", line)
            for line in b"\n".join(comment).decode("utf-8", errors="replace").split("\n")
        ]
        definition.docstring = "\n".join(line.rstrip() for line in cleaned).strip() or None

        marked = [
            " ".join(self._lines[n - 1].decode("utf-8", errors="replace").split())
            for n in above
            if n not in self._comments
        ]
        stack = [definition.outer]
        while stack:  # those inside the node, before its name
            node = stack.pop()
            for child in node.children:
                if child.type in attributes:
                    marked.append(" ".join(text_of(child).split()))
                elif child.type == "modifiers":
                    stack.append(child)
        definition.decorators = tuple(
            stripped for mark in marked if (stripped := mark.lstrip("@#").strip("[] "))
        )

    # --- chunks ----------------------------------------------------------------------------------

    def _add_all(self) -> None:
        self._add_between(self.definitions, 1, len(self._lines), ChunkKind.MODULE, None, ())

    def _add_between(
        self,
        definitions: list[Definition],
        first_line: int,
        last_line: int,
        gap: ChunkKind,
        qualname: str | None,
        context: tuple[str, ...],
    ) -> None:
        """The definitions, and the code between them as chunks of kind `gap`."""
        for definition in definitions:
            self._add_gap(gap, qualname, first_line, definition.first_line - 1, context)
            self._add_definition(definition, context)
            first_line = definition.last_line + 1
        self._add_gap(gap, qualname, first_line, last_line, context)

    def _add_gap(
        self, kind: ChunkKind, qualname: str | None, first: int, last: int, context: tuple[str, ...]
    ) -> None:
        if _CLOSERS.fullmatch(b"\n".join(self._lines[first - 1 : last])):
            return
        self._add(kind, qualname, first, last, context)

    def _add_definition(self, definition: Definition, context: tuple[str, ...]) -> None:
        name, first, last = definition.qualname, definition.first_line, definition.last_line
        if definition.kind in (SymbolKind.FUNCTION, SymbolKind.METHOD):
            is_method = definition.kind is SymbolKind.METHOD
            kind = ChunkKind.METHOD if is_method else ChunkKind.FUNCTION
            self._add(kind, name, first, last, context if is_method else (), definition)
            return
        inside = (definition.signature,) if definition.signature else ()
        if definition.is_impl:
            self._add_between(definition.members, first, last, ChunkKind.CLASS_BLOCK, name, inside)
            return
        if not definition.members:
            self._add(ChunkKind.CLASS, name, first, last, (), definition)
            return
        methods = tuple(m.qualname.rsplit(".", 1)[-1] for m in definition.members)
        start = definition.members[0].first_line
        self._add(ChunkKind.CLASS_HEADER, name, first, start - 1, methods, definition)
        self._add_between(definition.members, start, last, ChunkKind.CLASS_BLOCK, name, inside)

    def _add(
        self,
        kind: ChunkKind,
        qualname: str | None,
        first_line: int,
        last_line: int,
        context: tuple[str, ...],
        definition: Definition | None = None,
    ) -> None:
        parts = self._splitter.split(first_line, last_line)
        for number, (first, last) in enumerate(parts, start=1):
            raw = b"\n".join(self._lines[first - 1 : last])
            text = raw.decode("utf-8", errors="replace")
            self._seen[kind, qualname, text] += 1
            occurrence = self._seen[kind, qualname, text]
            named = (qualname,) if qualname is not None else ()
            chunk = Chunk(
                id=make_chunk_id(self._path, qualname, kind, text, occurrence),
                path=self._path,
                kind=kind,
                qualname=qualname,
                start_line=first,
                end_line=last,
                text=text,
                context="\n".join((self._path, *named, *context)),
                is_test=self._is_test,
                has_error=self._has_error,
                part=number,
                part_count=len(parts),
                signature=definition.signature if definition else None,
                docstring=definition.docstring if definition else None,
                decorators=definition.decorators if definition else (),
            )
            self.chunks.append(chunk)
            if definition is not None and number == 1:
                definition.chunk_id = chunk.id


def walk(definitions: list[Definition]) -> Iterator[Definition]:
    """Every definition with those inside it, in source order."""
    for definition in definitions:
        yield definition
        yield from walk(definition.members)
