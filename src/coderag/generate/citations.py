"""Check the citations of an answer against the context (decision G5).

A citation is `path:Lstart-end` (or `path:Lline`), usually in square brackets. It is valid when
the context has a block of that file whose lines contain the whole range. The check reads only
the answer and the blocks, so it needs no model: every citation is sorted as valid or invalid
with the reason, and the invalid ones are reported, never silently dropped.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from coderag.context.pack import Part

# path:L12 or path:L12-30 or path:L12-L30 (also an en dash); a path has a file extension. A
# source-looking path with a number and no L (`path:12-30`) is read too, to be reported as written
# in the wrong form: the model copied the header of a block and left the L out.
CITATION = re.compile(
    r"(?<![\w./-])(?P<path>\w[\w./-]*\.\w+):(?P<l>L)?(?P<start>\d+)"
    r"(?:\s*[-\u2013]\s*L?(?P<end>\d+))?"
)
# More ranges of the same file after a citation: `path:L541; L417-420` or `path:L22-24, L48-51`.
MORE_LINES = re.compile(r"\s*[;,]\s*L(?P<start>\d+)(?:\s*[-\u2013]\s*L?(?P<end>\d+))?")
SOURCE_EXTENSIONS = {"py", "pyi", "md", "rst", "toml", "cfg", "ini", "txt", "json", "yml", "yaml"}


@dataclass(frozen=True, slots=True)
class Citation:
    text: str  # as written, for the report
    path: str
    start: int
    end: int
    position: int  # where it starts in the answer
    has_l: bool = True  # written `path:L12`, not `path:12`


@dataclass(frozen=True, slots=True)
class Checked:
    citation: Citation
    valid: bool
    reason: str  # "" when valid


def parse_citations(answer: str) -> list[Citation]:
    """Every citation in the text, in order of appearance."""
    found = []
    for match in CITATION.finditer(answer):
        has_l = match["l"] is not None
        if not has_l and match["path"].rsplit(".", 1)[-1].lower() not in SOURCE_EXTENSIONS:
            continue  # `example.com:8000` is not a citation that lost its L
        start = int(match["start"])
        end = int(match["end"]) if match["end"] else start
        found.append(Citation(match.group(0), match["path"], start, end, match.start(), has_l))
        position = match.end()
        while has_l and (more := MORE_LINES.match(answer, position)):
            start = int(more["start"])
            end = int(more["end"]) if more["end"] else start
            text = more.group(0).lstrip(" ;,")
            found.append(
                Citation(f"{match['path']}:{text}", match["path"], start, end, more.start() + 1)
            )
            position = more.end()
    return found


def check_citation(citation: Citation, blocks: Sequence[Part]) -> Checked:
    if not citation.has_l:
        return Checked(citation, False, "written without the L before the line number")
    if citation.end < citation.start:
        return Checked(citation, False, "the range ends before it starts")
    if citation.start < 1:
        return Checked(citation, False, "line numbers start at 1")
    in_file = [block for block in blocks if block.path == citation.path]
    if not in_file:
        return Checked(citation, False, "the file is not in the context")
    for block in in_file:
        if block.start_line <= citation.start and citation.end <= block.end_line:
            return Checked(citation, True, "")
    spans = ", ".join(f"{b.start_line}-{b.end_line}" for b in in_file)
    return Checked(citation, False, f"the lines are not inside one block of the file ({spans})")


def check_citations(answer: str, blocks: Sequence[Part]) -> list[Checked]:
    return [check_citation(citation, blocks) for citation in parse_citations(answer)]


def invalid(checked: Sequence[Checked]) -> list[Checked]:
    return [item for item in checked if not item.valid]
