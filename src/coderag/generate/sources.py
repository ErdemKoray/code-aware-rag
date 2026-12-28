"""The blocks an answer was written from, and which of them it cited (decision P1, S16).

A client that shows an answer wants to show where it comes from: every block of the context with
its file, lines, names, why it is there and its search score, whether a valid citation of the
answer points into it, and every citation with the verdict of the check. This is the one place
that builds that list; the CLI and the HTTP API both read it.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from coderag.context.pack import Pack
from coderag.generate.citations import Checked


@dataclass(frozen=True, slots=True)
class SourceBlock:
    path: str
    start_line: int
    end_line: int
    names: tuple[str, ...]
    reasons: tuple[str, ...]
    score: float  # the best search score of its chunks; 0 when only the graph brought it
    cited: bool  # a valid citation of the answer falls inside it


@dataclass(frozen=True, slots=True)
class SourceCitation:
    text: str
    path: str
    start_line: int
    end_line: int
    valid: bool
    reason: str  # why it is not valid; empty when it is


def source_blocks(pack: Pack, citations: Sequence[Checked]) -> list[SourceBlock]:
    """The blocks of the pack in the order they were sent, each with whether it was cited."""
    valid = [item.citation for item in citations if item.valid]
    return [
        SourceBlock(
            path=part.path,
            start_line=part.start_line,
            end_line=part.end_line,
            names=part.names,
            reasons=part.reasons,
            score=part.score,
            cited=any(
                c.path == part.path and part.start_line <= c.start and c.end <= part.end_line
                for c in valid
            ),
        )
        for part in pack.parts
    ]


def source_citations(citations: Sequence[Checked]) -> list[SourceCitation]:
    return [
        SourceCitation(
            item.citation.text,
            item.citation.path,
            item.citation.start,
            item.citation.end,
            item.valid,
            item.reason,
        )
        for item in citations
    ]
