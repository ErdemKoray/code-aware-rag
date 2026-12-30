"""Where a file that is not code is cut (S26).

Every function gives the sections of a file, in order: line ranges with a name, which together hold
every line. YAML and JSON are cut at their keys, one level further down only where a section is too
large; SQL at its statements; a Dockerfile at its stages. A file that does not parse is not cut here
(None), and is then read in blocks of lines.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import tree_sitter_json
import tree_sitter_yaml
from tree_sitter import Language, Node, Parser

from coderag.parsing.python import line_range

# Neighbours that together stay within this many bytes are one section: `"name"`, `"version"` and
# `"private"` of a package.json say little apart.
SMALL = 500
_MAX_NAMES = 5
_MAX_NAME = 120

_YAML = Language(tree_sitter_yaml.language())
_JSON = Language(tree_sitter_json.language())


@dataclass(frozen=True, slots=True)
class Section:
    first: int  # 1-based, inclusive
    last: int
    names: tuple[str, ...] = ()

    @property
    def name(self) -> str | None:
        shown = [name[:_MAX_NAME] for name in self.names[:_MAX_NAMES]]
        return ", ".join([*shown, *(["..."] if len(self.names) > _MAX_NAMES else [])]) or None


class Lines:
    def __init__(self, source: bytes) -> None:
        self.source = source
        self.raw = source.split(b"\n")

    def __len__(self) -> int:
        return len(self.raw)

    def size(self, first: int, last: int) -> int:
        """The bytes of a range without the blank lines above it, which no chunk keeps: a file
        whose lines only move is cut as before."""
        while first < last and not self.raw[first - 1].strip():
            first += 1
        return sum(len(line) + 1 for line in self.raw[first - 1 : last])


Cut = Callable[[Lines, int], list[Section] | None]


def gather(lines: Lines, sections: Sequence[Section]) -> list[Section]:
    """Neighbours that are small together as one; those that share a line always."""
    made: list[Section] = []
    for section in sections:
        if made:
            before = made[-1]
            shared = section.first <= before.last
            if shared or lines.size(before.first, section.last) <= SMALL:
                last = max(before.last, section.last)
                names = tuple(dict.fromkeys(before.names + section.names))
                made[-1] = Section(before.first, last, names)
                continue
        made.append(section)
    return made


def _tiled(
    first: int, last: int, units: Sequence[tuple[Node, str]]
) -> list[tuple[int, int, Node, str]]:
    """The units with the lines between them: what stands above a unit belongs to it, and what
    follows the last one to that."""
    tiles = []
    start = first
    for number, (node, name) in enumerate(units):
        begin, end = line_range(node)
        end = last if number == len(units) - 1 else min(end, last)
        tiles.append((min(start, begin), end, node, name))
        start = end + 1
    return tiles


# --- YAML and JSON --------------------------------------------------------------------------------


_MAPPINGS = frozenset({"block_mapping", "flow_mapping", "object"})
_LISTS = frozenset({"block_sequence", "flow_sequence", "array"})
_PAIRS = frozenset({"block_mapping_pair", "flow_pair", "pair"})


def _text(node: Node | None) -> str:
    raw = node.text if node is not None else None
    return " ".join((raw or b"").decode("utf-8", errors="replace").split()).strip("\"'")


def _content(node: Node | None) -> Node | None:
    """The mapping or the list a value is; None for a scalar."""
    while node is not None and node.type not in _MAPPINGS | _LISTS:
        inner = [n for n in node.named_children if n.type not in ("comment", "tag", "anchor")]
        if len(inner) != 1 or node.type in _PAIRS:
            return None
        node = inner[0]
    return node


def _pairs(mapping: Node) -> list[Node]:
    return [child for child in mapping.named_children if child.type in _PAIRS]


def _children(node: Node | None, prefix: str) -> list[tuple[Node, str]]:
    content = _content(node)
    if content is None:
        return []
    if content.type in _MAPPINGS:
        dot = f"{prefix}." if prefix else ""
        return [(p, f"{dot}{_text(p.child_by_field_name('key'))}") for p in _pairs(content)]
    items = [child for child in content.named_children if child.type != "comment"]
    return [(item, f"{prefix}[{number}]") for number, item in enumerate(items)]


def _down(
    lines: Lines, limit: int, first: int, last: int, units: Sequence[tuple[Node, str]]
) -> list[Section]:
    found: list[Section] = []
    for start, end, node, name in _tiled(first, last, units):
        value = node.child_by_field_name("value") if node.type in _PAIRS else node
        inner = _children(value, name) if lines.size(start, end) > limit else []
        if inner:
            found += _down(lines, limit, start, end, inner)
        else:
            found.append(Section(start, end, (name,)))
    return gather(lines, found)


def _resource(document: Node) -> str | None:
    """`Deployment/api` for a document that describes something of Kubernetes."""
    content = _content(document)
    if content is None or content.type not in _MAPPINGS:
        return None
    values = {
        _text(p.child_by_field_name("key")): p.child_by_field_name("value") for p in _pairs(content)
    }
    if "apiVersion" not in values or "kind" not in values:
        return None
    of = {key.rpartition(".")[2]: pair for pair, key in _children(values.get("metadata"), "")}
    name = _text(of["name"].child_by_field_name("value")) if "name" in of else ""
    return f"{_text(values['kind'])}/{name}" if name else _text(values["kind"])


def yaml_sections(lines: Lines, limit: int) -> list[Section] | None:
    root = Parser(_YAML).parse(lines.source).root_node
    if root.has_error:
        return None
    documents = [
        (node, "")
        for node in root.named_children
        if node.type == "document" and any(n.type != "comment" for n in node.named_children)
    ]
    if not documents:  # nothing but comments
        return [Section(1, len(lines))]
    found: list[Section] = []
    for first, last, document, _ in _tiled(1, len(lines), documents):
        name = _resource(document)
        if name is not None and lines.size(first, last) <= limit:
            found.append(Section(first, last, (name,)))
            continue
        units = _children(document, name or "")
        found += _down(lines, limit, first, last, units) if units else [Section(first, last)]
    return found


def json_sections(lines: Lines, limit: int) -> list[Section] | None:
    root = Parser(_JSON).parse(lines.source).root_node
    values = [node for node in root.named_children if node.type != "comment"]
    if root.has_error or len(values) != 1:
        return None
    units = _children(values[0], "")
    if not units:
        return [Section(1, len(lines))]
    if units[0][1].startswith("[") and len(lines.source) <= limit:  # a short list is one thing
        return [Section(1, len(lines))]
    return _down(lines, limit, 1, len(lines), units)


# --- SQL ------------------------------------------------------------------------------------------

_SQL_TOKEN = re.compile(
    r"""
      (?P<skip> --[^\n]* | /\*.*?(?:\*/|\Z) | '(?:[^']|'')*(?:'|\Z) | "[^"]*(?:"|\Z)
        | `[^`]*(?:`|\Z)
        | \$(?P<tag>\w*)\$.*?(?:\$(?P=tag)\$|\Z) )
    | (?P<go> ^[ \t]*GO[ \t]*\r?$ )
    | (?P<delimiter> ^[ \t]*DELIMITER[ \t]+(?P<mark>\S+)[^\n]*$ )
    | (?P<block> \b(?:BEGIN|CASE)\b )
    | (?P<end> \bEND\b (?! \s+(?:IF|LOOP|WHILE|REPEAT|FOR)\b ) (?:\s+CASE\b)? )
    | (?P<word> \w+ )
    | (?P<mark_> [^\w\s] )
    """,
    re.VERBOSE | re.DOTALL | re.IGNORECASE | re.MULTILINE,
)
_ROUTINE = re.compile(
    r"\s*(?:CREATE|ALTER)\s+(?:OR\s+\w+\s+)?(?:DEFINER\s*=\s*\S+\s+|TEMP(?:ORARY)?\s+)?"
    r"(?:TRIGGER|PROC(?:EDURE)?|FUNCTION|EVENT|PACKAGE)\b",
    re.IGNORECASE,
)
_WHAT = re.compile(
    r"""\s*(?:
      (?P<verb>CREATE|ALTER|DROP)\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?
      (?:(?:GLOBAL|LOCAL|TEMP|TEMPORARY|UNLOGGED|UNIQUE|CLUSTERED|NONCLUSTERED|MATERIALIZED
           |EXTERNAL|VIRTUAL|CONSTRAINT|RECURSIVE)\s+)*
      (?P<kind>\w+)\s+(?:CONCURRENTLY\s+)?(?:IF\s+(?:NOT\s+)?EXISTS\s+)?(?:ONLY\s+)?
    | (?P<change>INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE\s+TABLE|COPY)\s+
    )(?P<name>[\w."`\[\]]+)""",
    re.VERBOSE | re.IGNORECASE,
)


def _bare(statement: str) -> str:
    """A statement without its comments and the lines that only end others."""
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", statement, flags=re.DOTALL)
    return re.sub(r"(?im)^[ \t]*(?:GO|DELIMITER\b.*)[ \t]*\r?$", "", text).strip()


def _statement_name(bare: str) -> str:
    found = _WHAT.match(bare)
    if found is None:
        words = bare.split()
        return words[0].upper()[:20] if words and words[0].isalpha() else "statement"
    what = f"{found['verb']} {found['kind']}" if found["verb"] else found["change"]
    name = re.sub(r"[\"`\[\]]", "", found["name"])
    return f"{' '.join(what.upper().split())} {name}"


def sql_sections(lines: Lines, limit: int) -> list[Section] | None:
    text = lines.source.decode("utf-8", errors="replace")
    newlines = [found.start() for found in re.finditer("\n", text)]
    ends: list[tuple[int, int]] = []  # (start, end) of every statement, in characters
    start = depth = 0
    body: int | None = None  # where the statement itself begins, after its comments
    mark = ";"

    def close(end: int) -> None:
        nonlocal start, depth, body
        if body is not None:
            ends.append((start, end))
            start = end
        depth, body = 0, None

    position = 0
    while (token := _SQL_TOKEN.search(text, position)) is not None:
        position = max(token.end(), token.start() + 1)
        if token["go"] is not None or token["delimiter"] is not None:
            close(token.end())
            mark = token["mark"] or mark
        elif mark != ";" and text.startswith(mark, token.start()):
            position = token.start() + len(mark)
            close(position)
        elif token["mark_"] == ";" and mark == ";" and depth <= 0:
            close(token.end())
        elif token["skip"] is None or not token["skip"].startswith(("--", "/*")):
            body = token.start() if body is None else body
            if token["block"] and _ROUTINE.match(text, body):
                depth += 1
            elif token["end"] and depth:
                depth -= 1
    close(len(text))
    if not ends:
        return [Section(1, len(lines))]

    def line_of(offset: int) -> int:
        low, high = 0, len(newlines)
        while low < high:
            middle = (low + high) // 2
            low, high = (middle + 1, high) if newlines[middle] < offset else (low, middle)
        return low + 1

    found: list[Section] = []
    short: list[Section] = []  # neighbours of one line: a run of CREATE INDEX or INSERT
    first = 1
    for number, (begin, end) in enumerate(ends):
        last = len(lines) if number == len(ends) - 1 else line_of(end - 1)
        bare = _bare(text[begin:end])
        section = Section(min(first, last), last, (_statement_name(bare),))
        first = max(first, last + 1)
        if "\n" not in bare:
            short.append(section)
            continue
        found += [*gather(lines, short), section]
        short = []
    return _apart([*found, *gather(lines, short)])


def _apart(sections: Sequence[Section]) -> list[Section]:
    """Sections that share a line as one."""
    made: list[Section] = []
    for section in sections:
        if made and section.first <= made[-1].last:
            names = tuple(dict.fromkeys(made[-1].names + section.names))
            made[-1] = Section(made[-1].first, max(made[-1].last, section.last), names)
        else:
            made.append(section)
    return made


# --- Dockerfile -----------------------------------------------------------------------------------

_FROM = re.compile(
    rb"^\s*FROM\s+(?:--\S+\s+)*(?P<image>\S+)(?:\s+AS\s+(?P<stage>\S+))?", re.IGNORECASE
)


def dockerfile_sections(lines: Lines, limit: int) -> list[Section] | None:
    starts: list[tuple[int, str]] = []
    continued = False
    for number, line in enumerate(lines.raw, start=1):
        found = None if continued else _FROM.match(line)
        bare = line.strip()
        if found is not None:
            name = (found["stage"] or found["image"]).decode("utf-8", errors="replace")
            first = number
            while first > 1 and lines.raw[first - 2].lstrip().startswith(b"#"):
                first -= 1
            starts.append((first if starts else 1, name))
        if not bare.startswith(b"#"):  # a comment may stand between the lines of one instruction
            continued = bare.endswith(b"\\")
    if not starts:
        return None
    ends = [first - 1 for first, _ in starts[1:]] + [len(lines)]
    return [Section(first, last, (name,)) for (first, name), last in zip(starts, ends, strict=True)]


def whole(lines: Lines, limit: int) -> list[Section] | None:
    """Plain text has no sections: it is only cut for its size."""
    return None
