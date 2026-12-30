"""Are the chunks of the basic readers whole definitions? The check of S05, for all (S26).

For Python the chunks were compared with `ast`, a parser that shares nothing with the chunker. The
other languages have no second parser here, so the grammar that cut the file also checks it, but by
another way: the file is parsed again and every chunk is held against the nodes of the tree, and
then the text of the chunk alone is parsed. A wrong idea of the grammar itself would not show; the
hand-written lists of `tests/polyglot.py` are for that.

    python -m coderag.eval.boundaries data/out/s26/repo

Per file: `aligned` (a definition chunk begins, below its comments and attributes, and ends where a
definition of the tree does), `parses` (its text alone has no syntax error; only files without one
count), `lines` (every line with content is in one chunk) and `size`.
"""

import argparse
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path

from tree_sitter import Node, Parser

from coderag.adapters.basic.adapter import BASIC, BasicAdapter
from coderag.adapters.basic.languages import SPECS, grammar_of
from coderag.adapters.contract import ReadOptions
from coderag.chunking.model import Chunk, ChunkKind
from coderag.parsing.python import line_range

_DEFINITIONS = (ChunkKind.FUNCTION, ChunkKind.METHOD, ChunkKind.CLASS, ChunkKind.CLASS_HEADER)
_CLOSING = re.compile(r"(?:[\s)}\];,]|\bend\b|\?>)*")
# What a piece of a file may stand in to be a file of its own: before and behind it.
_AROUND: dict[str, tuple[tuple[str, str], ...]] = {
    "typescript": (("", ""), ("abstract class X {\n", "\n}")),
    "javascript": (("", ""), ("class X {\n", "\n}")),
    "csharp": (("", ""), ("class X {\n", "\n}")),
    "java": (("", ""), ("record X() {\n", "\n}"), ("class X {\n", "\n}")),
    "go": (("package p\n", ""), ("package p\ntype (\n", "\n)")),
    "rust": (("", ""), ("impl X {\n", "\n}"), ("trait X {\n", "\n}")),
    "php": (("<?php\n", ""), ("<?php class X {\n", "\n}"), ("", "")),
    "ruby": (("", ""),),
}


@dataclass(slots=True)
class Outcome:
    counts: Counter[str] = field(default_factory=Counter)
    problems: list[str] = field(default_factory=list)

    def add(self, other: "Outcome") -> None:
        self.counts += other.counts
        self.problems += other.problems


def _spans(root: Node, adapter: BasicAdapter) -> set[tuple[int, int]]:
    """The lines of every definition of the tree, alone and with what stands around it."""
    spec = adapter.spec
    wanted = spec.functions | spec.types.keys()
    holders = spec.around | {
        "lexical_declaration", "variable_declaration", "public_field_definition",
        "field_definition", "expression_statement",
    }  # fmt: skip
    found = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in wanted or node.type in holders:
            found.add(line_range(node))
        stack += node.named_children
    return found


def _marked_lines(root: Node, adapter: BasicAdapter) -> set[int]:
    marks = adapter.spec.comments | adapter.spec.attributes
    found: set[int] = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in marks:
            first, last = line_range(node)
            found.update(range(first, last + 1))
        stack += node.named_children
    return found


def check_file(adapter: BasicAdapter, source: bytes, path: str, max_bytes: int) -> Outcome:
    grammar = grammar_of(
        SPECS.index(adapter.spec), adapter.spec.suffixes[Path(path).suffix.lower()]
    )
    parser = Parser(grammar.language)
    root = parser.parse(source).root_node
    chunks = adapter.read(source, path, ReadOptions(max_bytes)).chunks
    lines = [line.rstrip("\r") for line in source.decode("utf-8", "replace").split("\n")]
    spans, marked = _spans(root, adapter), _marked_lines(root, adapter)
    out = Outcome()
    out.counts["files"] = 1
    out.counts["files_with_errors"] = int(root.has_error)

    def units() -> list[list[Chunk]]:
        """The parts of each definition together."""
        numbered = groupby(enumerate(chunks), key=lambda pair: pair[0] - pair[1].part)
        groups = [[chunk for _, chunk in group] for _, group in numbered]
        return [group for group in groups if group[0].kind in _DEFINITIONS]

    for unit in units():
        out.counts["definitions"] += 1
        first, last = unit[0].start_line, unit[-1].end_line
        name = f"{path}:{first}-{last} {unit[0].qualname}"
        starts = [first]  # below the comments and the attributes that belong to it
        while starts[-1] in marked and starts[-1] < last:
            starts.append(starts[-1] + 1)
        if unit[0].kind is ChunkKind.CLASS_HEADER:
            aligned = any(a in starts and b >= last for a, b in spans)
        else:
            aligned = any((start, last) in spans for start in starts)
        out.counts["aligned"] += aligned
        if not aligned:
            out.problems.append(f"{name}: no definition has these lines")
        if root.has_error:
            continue
        out.counts["parsed_alone"] += 1
        text = "\n".join(lines[first - 1 : last])
        closers = ("",)
        if unit[0].kind is ChunkKind.CLASS_HEADER:
            closers = ("\nend",) if adapter.language == "ruby" else ("\n}",)
        good = any(
            not parser.parse(f"{before}{text}{closer}{after}\n".encode()).root_node.has_error
            for before, after in _AROUND[adapter.language]
            for closer in closers
        )
        out.counts["parses"] += good
        if not good:
            out.problems.append(f"{name}: does not parse alone")

    held = Counter(n for c in chunks for n in range(c.start_line, c.end_line + 1))
    twice = [number for number, count in held.items() if count > 1]
    lost = [
        number
        for number, line in enumerate(lines, start=1)
        if number not in held and _CLOSING.fullmatch(line) is None
    ]
    if twice or lost:
        out.problems.append(f"{path}: lines {lost[:5]} in no chunk, {twice[:5]} in two")
    out.counts["lines_wrong"] = len(twice) + len(lost)
    big = [c for c in chunks if c.size_bytes > max_bytes and c.start_line != c.end_line]
    out.counts["too_large"] = len(big)
    out.problems += [f"{path}:{c.start_line}: over the size limit" for c in big]
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.boundaries", description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--max-chunk-bytes", type=int, default=4_000)
    parser.add_argument("--max-file-bytes", type=int, default=500_000)
    parser.add_argument("--problems", type=int, default=20, help="how many to print")
    arguments = parser.parse_args(argv)
    total: dict[str, Outcome] = {}
    for file in sorted(arguments.root.rglob("*")):
        if not file.is_file() or file.stat().st_size > arguments.max_file_bytes:
            continue
        path = file.relative_to(arguments.root).as_posix()
        for adapter in BASIC:
            if adapter.claims(path) and "node_modules" not in path:
                found = check_file(adapter, file.read_bytes(), path, arguments.max_chunk_bytes)
                total.setdefault(adapter.language, Outcome()).add(found)
    problems = [problem for outcome in total.values() for problem in outcome.problems]
    for language, outcome in sorted(total.items()):
        counts = outcome.counts
        print(
            f"{language:<11} {counts['files']:>5} files ({counts['files_with_errors']} with syntax "
            f"errors) {counts['definitions']:>6} definitions: {counts['aligned']} aligned, "
            f"{counts['parses']} of {counts['parsed_alone']} parse alone; "
            f"{counts['lines_wrong']} lines wrong, {counts['too_large']} too large"
        )
    for problem in problems[: arguments.problems]:
        print(f"  {problem}")
    print(f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
