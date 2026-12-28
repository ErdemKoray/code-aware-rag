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

# path:L12 or path:L12-30 or path:L12-L30 (also an en dash); a path has a file extension.
CITATION = re.compile(
    r"(?<![\w./-])(?P<path>\w[\w./-]*\.\w+):L(?P<start>\d+)(?:\s*[-\u2013]\s*L?(?P<end>\d+))?"
)


@dataclass(frozen=True, slots=True)
class Citation:
    text: str  # as written, for the report
    path: str
    start: int
    end: int
    position: int  # where it starts in the answer


@dataclass(frozen=True, slots=True)
class Checked:
    citation: Citation
    valid: bool
    reason: str  # "" when valid


def parse_citations(answer: str) -> list[Citation]:
    """Every citation in the text, in order of appearance."""
    found = []
    for match in CITATION.finditer(answer):
        start = int(match["start"])
        end = int(match["end"]) if match["end"] else start
        found.append(Citation(match.group(0), match["path"], start, end, match.start()))
    return found


def check_citation(citation: Citation, blocks: Sequence[Part]) -> Checked:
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
