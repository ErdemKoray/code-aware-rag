import bisect
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from tree_sitter import Node

from coderag.adapters.records import Extracted
from coderag.chunking.calls import FileCalls
from coderag.chunking.definition import (
    decorators_of,
    docstring_of,
    module_docstring_of,
    signature_of,
)
from coderag.chunking.imports import FileImports
from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.chunking.split import LineSplitter
from coderag.parsing.python import capture, compile_query, line_range
from coderag.scan import is_test_path

_COMMENTS = compile_query("(comment) @comment")


@dataclass(frozen=True, slots=True)
class _Definition:
    """A function or class that can get a chunk of its own."""

    outer: Node  # the decorated_definition if there are decorators, else the same as node
    node: Node  # the function_definition or class_definition
    name: str

    @property
    def is_class(self) -> bool:
        return self.node.type == "class_definition"


def _as_definition(node: Node) -> _Definition | None:
    inner = node
    if node.type == "decorated_definition":
        inner = node.child_by_field_name("definition") or node
    if inner.type not in ("function_definition", "class_definition"):
        return None
    name = inner.child_by_field_name("name")
    # Error recovery can leave a definition without a usable name.
    if name is None or not name.text:
        return None
    return _Definition(node, inner, name.text.decode("utf-8", errors="replace"))


def _definitions(parent: Node) -> list[_Definition]:
    """The definitions that are direct children of a module or a class body."""
    found = (_as_definition(child) for child in parent.named_children)
    return [definition for definition in found if definition is not None]


def _outermost_definitions(scope: Node) -> Iterator[_Definition]:
    """Every definition in a scope, also inside if/try/..., but not inside another one."""
    # Iterative, because long expression chains make very deep trees.
    stack = list(reversed(scope.named_children))
    while stack:
        node = stack.pop()
        definition = _as_definition(node)
        if definition is not None:
            yield definition
        else:
            stack.extend(reversed(node.named_children))


def _comment_only_lines(root: Node, lines: list[bytes]) -> frozenset[int]:
    """1-based numbers of the lines that hold a comment and nothing before it."""
    found: set[int] = set()
    # tree-sitter knows a "#" inside a string is not a comment.
    for node in capture(_COMMENTS, root).get("comment", ()):
        row, column = node.start_point
        if not lines[row][:column].strip():
            found.add(row + 1)
    return frozenset(found)


@dataclass(frozen=True, slots=True)
class _Member:
    """A definition that gets its own chunk, with the lines it owns."""

    definition: _Definition
    first_line: int  # includes decorators and the comment lines directly above
    last_line: int


def _method_label(method: _Definition) -> str:
    keyword = "async def" if method.node.children[0].type == "async" else "def"
    return f"{keyword} {method.name}"


class _Declared:
    """Where the facts of a file belong. `found` is in the order of their first lines."""

    def __init__(self, found: Sequence[Extracted]) -> None:
        self._lines = [item.fact.location.start_line for item in found]
        self._own: dict[int, list[int]] = {}
        for index, item in enumerate(found):
            if item.unit is not None:
                self._own.setdefault(item.unit, []).append(index)

    def in_part(self, first_line: int, last_line: int, definition: Node | None) -> tuple[int, ...]:
        """Indexes of the facts declared on first_line..last_line, and of those in the decorators
        and signature of `definition` (what the part belongs to), in source order."""
        start = bisect.bisect_left(self._lines, first_line)
        end = bisect.bisect_right(self._lines, last_line)
        wanted = set(range(start, end))
        if definition is not None:
            wanted.update(self._own.get(definition.start_byte, ()))
        return tuple(sorted(wanted))


class _FileChunks:
    """Collects the chunks of one file and keeps their ids unique.

    Lines are owned, so that every non-blank line ends up in exactly one chunk: each
    member takes its own line range, and the lines left between members become blocks.
    """

    def __init__(
        self,
        source: bytes,
        path: str,
        root: Node,
        has_error: bool,
        max_chunk_bytes: int,
        calls: FileCalls,
        found: Sequence[Extracted],
    ) -> None:
        self._source = source
        # Split on "\n" only, which is how tree-sitter counts rows.
        self._lines = source.split(b"\n")
        self._comment_lines = _comment_only_lines(root, self._lines)
        self._splitter = LineSplitter(root, self._lines, self._comment_lines, max_chunk_bytes)
        self._path = path
        self._has_error = has_error
        self._module_docstring = module_docstring_of(root)
        self._imports = FileImports(root)
        self._calls = calls
        self._found = _Declared(found)
        self._is_test = is_test_path(path)
        self._seen: Counter[tuple[ChunkKind, str | None, str]] = Counter()
        self.chunks: list[Chunk] = []
        self.declared: list[tuple[int, ...]] = []  # of each chunk: indexes into `found`

    def add(
        self,
        kind: ChunkKind,
        qualname: str | None,
        first_line: int,
        last_line: int,
        context: tuple[str, ...],
        unchunked: list[tuple[str, int]] | None = None,
        definition: _Definition | None = None,
    ) -> None:
        """Add the unit on lines first_line..last_line, as several parts if it is too big.

        Blank edges are dropped, and a range of blank lines adds nothing. unchunked lists
        (name, line) of definitions that have no chunk of their own; each part records the
        ones that start inside it in its defined_names. definition is the function or class
        the unit is made of, if any: what it says about itself goes on every part.
        """
        signature = None
        docstring = None
        decorators: tuple[str, ...] = ()
        # What the decorators and the signature of the unit declare goes on every part.
        owner = definition.outer if definition is not None else None
        if definition is not None:
            signature = signature_of(definition.node, self._source) or None
            docstring = docstring_of(definition.node)
            decorators = decorators_of(definition.outer, self._source)
        parts = self._splitter.split(first_line, last_line)
        if kind is ChunkKind.MODULE and self._module_docstring is not None and parts:
            # The module docstring goes with the module chunk it is in, on every part.
            text, line = self._module_docstring
            if parts[0][0] <= line <= parts[-1][1]:
                docstring = text
        for number, (part_first, part_last) in enumerate(parts, start=1):
            raw = b"\n".join(self._lines[part_first - 1 : part_last])
            text = raw.decode("utf-8", errors="replace")
            self._seen[(kind, qualname, text)] += 1
            occurrence = self._seen[(kind, qualname, text)]
            self.chunks.append(
                Chunk(
                    id=make_chunk_id(self._path, qualname, kind, text, occurrence),
                    path=self._path,
                    kind=kind,
                    qualname=qualname,
                    start_line=part_first,
                    end_line=part_last,
                    text=text,
                    context="\n".join(context),
                    is_test=self._is_test,
                    has_error=self._has_error,
                    defined_names=tuple(
                        name for name, line in unchunked or () if part_first <= line <= part_last
                    ),
                    part=number,
                    part_count=len(parts),
                    signature=signature,
                    docstring=docstring,
                    decorators=decorators,
                    imports=self._imports.used_in(part_first, part_last),
                    calls=self._calls.names_in(part_first, part_last),
                )
            )
            self.declared.append(self._found.in_part(part_first, part_last, owner))

    def add_module(self, root: Node) -> None:
        members = self._members(_definitions(root), floor=0)
        unchunked = self._unchunked(root, members, prefix="")
        next_line = 1
        for member in members:
            self.add(
                ChunkKind.MODULE, None, next_line, member.first_line - 1, (self._path,), unchunked
            )
            name = member.definition.name
            if member.definition.is_class:
                self.add_class(member, name)
            else:
                self.add(
                    ChunkKind.FUNCTION,
                    name,
                    member.first_line,
                    member.last_line,
                    (self._path, name),
                    definition=member.definition,
                )
            next_line = member.last_line + 1
        self.add(ChunkKind.MODULE, None, next_line, len(self._lines), (self._path,), unchunked)

    def add_class(self, cls: _Member, qualname: str) -> None:
        """A class with methods or inner classes is split; any other class stays whole."""
        node = cls.definition.node
        body = node.child_by_field_name("body")
        colon = next((child for child in node.children if child.type == ":"), None)
        members: list[_Member] = []
        if body is not None and colon is not None:
            # A member starting on the header's own line cannot be separated from it.
            members = self._members(_definitions(body), floor=line_range(colon)[0])
        unchunked = [] if body is None else self._unchunked(body, members, f"{qualname}.")

        if not members:
            self.add(
                ChunkKind.CLASS,
                qualname,
                cls.first_line,
                cls.last_line,
                (self._path, qualname),
                unchunked,
                cls.definition,
            )
            return

        signature = self._source[node.start_byte : colon.end_byte].decode("utf-8", errors="replace")
        methods = tuple(
            _method_label(member.definition) for member in members if not member.definition.is_class
        )
        self.add(
            ChunkKind.CLASS_HEADER,
            qualname,
            cls.first_line,
            members[0].first_line - 1,
            (self._path, qualname, *methods),
            unchunked,
            cls.definition,
        )
        block_context = (self._path, qualname, signature)
        next_line = members[0].first_line
        for member in members:
            self.add(
                ChunkKind.CLASS_BLOCK,
                qualname,
                next_line,
                member.first_line - 1,
                block_context,
                unchunked,
            )
            member_name = f"{qualname}.{member.definition.name}"
            if member.definition.is_class:
                self.add_class(member, member_name)
            else:
                self.add(
                    ChunkKind.METHOD,
                    member_name,
                    member.first_line,
                    member.last_line,
                    (self._path, member_name, signature),
                    definition=member.definition,
                )
            next_line = member.last_line + 1
        self.add(
            ChunkKind.CLASS_BLOCK, qualname, next_line, cls.last_line, block_context, unchunked
        )

    def _members(self, definitions: list[_Definition], floor: int) -> list[_Member]:
        """Give each definition its lines; floor is the last line already taken.

        Decorators are part of the outer node. Comment lines directly above (no blank
        line between) are added, as long as nothing else owns them. A definition that
        starts on a taken line stays with whatever owns that line.
        """
        members: list[_Member] = []
        for definition in definitions:
            first_line, last_line = line_range(definition.outer)
            if first_line <= floor:
                continue
            while first_line - 1 > floor and first_line - 1 in self._comment_lines:
                first_line -= 1
            members.append(_Member(definition, first_line, last_line))
            floor = last_line
        return members

    def _unchunked(self, scope: Node, members: list[_Member], prefix: str) -> list[tuple[str, int]]:
        """(qualified name, first line) of the definitions in a scope without own chunks."""
        chunked = {member.definition.outer.start_byte for member in members}
        return [
            (f"{prefix}{definition.name}", line_range(definition.outer)[0])
            for definition in _outermost_definitions(scope)
            if definition.outer.start_byte not in chunked
        ]


def chunk_tree(
    source: bytes,
    path: str,
    root: Node,
    has_error: bool,
    max_chunk_bytes: int,
    calls: FileCalls,
    found: Sequence[Extracted] = (),
) -> tuple[list[Chunk], list[tuple[int, ...]]]:
    """Split a parsed file into chunks, in source order, and say for each chunk which of the facts
    `found` (sorted by line) it holds, as indexes: the facts get their ids and owners later.

    Every non-blank line belongs to exactly one chunk. A chunk's text is at most max_chunk_bytes of
    UTF-8, unless it is a single longer line. Raises ValueError for a non-positive limit.
    """
    if max_chunk_bytes <= 0:
        raise ValueError("max_chunk_bytes must be > 0")
    file_chunks = _FileChunks(source, path, root, has_error, max_chunk_bytes, calls, found)
    file_chunks.add_module(root)
    return file_chunks.chunks, file_chunks.declared


def chunk_source(source: bytes, path: str, max_chunk_bytes: int) -> tuple[Chunk, ...]:
    """The chunks of one Python file as its adapter makes them, for a caller that needs nothing
    else of the reading. path is repo-relative, "/" separated. Never raises on bad syntax."""
    # Imported here because the adapter is made from this module.
    from coderag.adapters.contract import ReadOptions
    from coderag.adapters.python.adapter import PythonAdapter

    return PythonAdapter().read(source, path, ReadOptions(max_chunk_bytes)).chunks
