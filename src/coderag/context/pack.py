"""Pack chunks into a context that fits a token budget (S14).

The pieces come in order of importance (`priority`, 0 is the most important): the search
results first, what the graph added after them. The pack takes them in that order and keeps a
piece only if the whole pack, as it would be printed, still fits the budget; a piece that does
not fit is left out and the next one is tried (a smaller one may fit). So the budget is never
exceeded, whatever the pieces, and what is left out is the least important.

What is kept is tidied before it is printed:

- the same chunk named twice (a search result that is also the callee of another) is one piece,
  with both reasons;
- chunks of one file whose line ranges overlap or touch are one part, the union of their lines,
  so no line is printed twice and neighbouring code reads as one block;
- every part has a header `### path:start-end`, with the names it holds and why it is there;
- the parts are in a fixed order: files by their most important piece, lines from the top.

Tokens are counted with `budget_tokens` (a count meant to be at least what the model counts) on
the text of each part as printed; the total is the sum over the parts, which is never less than
the count of the whole text, so the printed pack is within the budget by the same count.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from coderag.embed.tokens import budget_tokens
from coderag.index.store import Hit

TokenCount = Callable[[str], int]


@dataclass(frozen=True, slots=True)
class Piece:
    """A chunk that wants to be in the context, and why."""

    hit: Hit
    reason: str  # for example "search result 3" or "callee of app/main.py::read_items"
    priority: int  # 0 is the most important


@dataclass(frozen=True, slots=True)
class Part:
    """One block of the printed context: lines `start_line` to `end_line` of a file."""

    path: str
    start_line: int
    end_line: int
    text: str
    names: tuple[str, ...]  # qualified names of the chunks in it ("<module>" for module code)
    reasons: tuple[str, ...]
    priority: int  # that of its most important piece
    chunk_ids: tuple[str, ...]
    score: float = 0.0  # the best search score of its chunks (0 for what only the graph added)

    def render(self, numbered: bool = False) -> str:
        """The block as printed; `numbered` is the form the model gets: the header is written as a
        citation (`path:Lstart-end` with an L) and every line has its line number of the file."""
        names = ", ".join(self.names)
        why = "; ".join(self.reasons)
        if not numbered:
            header = f"### {self.path}:{self.start_line}-{self.end_line}\n# {names} | {why}\n"
            return header + self.text
        # The numbered header is written as a citation is (`path:Lstart-end`): the model copies it.
        header = f"### {self.path}:L{self.start_line}-{self.end_line}\n# {names} | {why}\n"
        lines = self.text.split("\n")
        width = len(str(self.start_line + len(lines) - 1))
        body = "\n".join(
            f"{number:>{width}}| {line}" for number, line in enumerate(lines, self.start_line)
        )
        return header + body


@dataclass(frozen=True, slots=True)
class Pack:
    parts: tuple[Part, ...]
    tokens: int  # as counted for the budget
    budget: int
    left_out: tuple[Piece, ...]  # pieces that did not fit, most important first

    @property
    def files(self) -> tuple[str, ...]:
        """The files of the parts, in the order they are printed, each once."""
        return tuple(dict.fromkeys(part.path for part in self.parts))

    def render(self, numbered: bool = False) -> str:
        return "\n\n".join(part.render(numbered) for part in self.parts)


def _name(hit: Hit) -> str:
    return hit.qualified_name or "<module>"


def _lines_of(hit: Hit) -> list[str]:
    return hit.text.split("\n")


def _unique(pieces: Sequence[Piece]) -> list[Piece]:
    """One piece per chunk: the most important one, with the reasons of all of them."""
    ordered = sorted(
        pieces, key=lambda p: (p.priority, p.hit.path, p.hit.start_line, p.hit.chunk_id, p.reason)
    )
    reasons: dict[str, list[str]] = {}
    for piece in ordered:
        found = reasons.setdefault(piece.hit.chunk_id, [])
        if piece.reason not in found:
            found.append(piece.reason)
    seen: set[str] = set()
    unique = []
    for piece in ordered:
        if piece.hit.chunk_id not in seen:
            seen.add(piece.hit.chunk_id)
            unique.append(Piece(piece.hit, "; ".join(reasons[piece.hit.chunk_id]), piece.priority))
    return unique


def build_parts(pieces: Sequence[Piece]) -> list[Part]:
    """The parts of a set of pieces: overlapping or touching ranges of a file become one part."""
    by_file: dict[str, list[Piece]] = {}
    for piece in pieces:
        by_file.setdefault(piece.hit.path, []).append(piece)
    parts: list[Part] = []
    for path, group in by_file.items():
        group = sorted(group, key=lambda p: (p.hit.start_line, p.hit.end_line, p.hit.chunk_id))
        cluster: list[Piece] = []
        reach = 0
        for piece in group:
            first = piece.hit.start_line
            if cluster and first > reach + 1:
                parts.append(_part(path, cluster))
                cluster = []
            if not cluster:
                reach = 0
            cluster.append(piece)
            reach = max(reach, piece.hit.start_line + len(_lines_of(piece.hit)) - 1)
        if cluster:
            parts.append(_part(path, cluster))
    return parts


def _part(path: str, cluster: list[Piece]) -> Part:
    lines: dict[int, str] = {}
    # The most important chunk decides a line two chunks disagree on (chunks of one index do not).
    for piece in sorted(cluster, key=lambda p: (p.priority, p.hit.chunk_id), reverse=True):
        for offset, line in enumerate(_lines_of(piece.hit)):
            lines[piece.hit.start_line + offset] = line
    first, last = min(lines), max(lines)
    by_importance = sorted(cluster, key=lambda p: (p.priority, p.hit.start_line, p.hit.chunk_id))
    names = tuple(dict.fromkeys(_name(piece.hit) for piece in sorted(
        cluster, key=lambda p: (p.hit.start_line, p.hit.chunk_id)
    )))  # fmt: skip
    reasons = tuple(dict.fromkeys(piece.reason for piece in by_importance))
    return Part(
        path=path,
        start_line=first,
        end_line=last,
        text="\n".join(lines.get(number, "") for number in range(first, last + 1)),
        names=names,
        reasons=reasons,
        priority=by_importance[0].priority,
        chunk_ids=tuple(sorted(piece.hit.chunk_id for piece in cluster)),
        score=max(piece.hit.score for piece in cluster),
    )


def _ordered(parts: list[Part]) -> list[Part]:
    """Files by the most important part they hold, then their parts from the top."""
    best: dict[str, int] = {}
    for part in parts:
        best[part.path] = min(best.get(part.path, part.priority), part.priority)
    return sorted(parts, key=lambda p: (best[p.path], p.path, p.start_line))


def pack(pieces: Sequence[Piece], budget: int, count: TokenCount = budget_tokens) -> Pack:
    """The most important pieces that fit `budget` tokens, as tidy parts."""
    kept: list[Piece] = []
    left_out: list[Piece] = []
    tokens = 0
    for piece in _unique(pieces):
        trial = build_parts([*kept, piece])
        cost = sum(count(part.render()) for part in trial)
        if cost <= budget:
            kept.append(piece)
            tokens = cost
        else:
            left_out.append(piece)
    parts = _ordered(build_parts(kept)) if kept else []
    return Pack(tuple(parts), tokens, budget, tuple(left_out))
