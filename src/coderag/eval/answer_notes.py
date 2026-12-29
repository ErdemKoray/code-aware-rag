"""What a correct answer must say: the key points of every golden question (S17).

`eval/answer_notes.jsonl` has one line per golden question: 3 to 5 key points, each a fact a
correct answer states, with the words ("terms") the answer would use for it and the place in the
code that shows it (file, lines and a verbatim quote). The notes were written from the FastAPI
clone alone, by an agent that did not see this project; `verify_note` checks every point against
the clone (the file and lines exist, the quote and every term are in those lines), so a point
that is not in the code cannot stay. The judge reads the points as the reference, and the
share of points whose terms an answer mentions is one of the signals the judge is checked against.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MIN_POINTS, MAX_POINTS = 3, 5
MAX_SPAN = 40  # lines a point may cite
MIN_QUOTE = 8  # characters
ROOTS = ("fastapi/", "tests/")
SUFFIXES = (".py",)
# The points of the documentation questions cite the Markdown instead (S23).
DOC_ROOTS = ("docs/", "README.md")
DOC_SUFFIXES = (".md",)


@dataclass(frozen=True, slots=True, kw_only=True)
class KeyPoint:
    point: str
    terms: tuple[str, ...]
    file: str
    start: int
    end: int
    quote: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AnswerNote:
    id: str
    points: tuple[KeyPoint, ...]


def parse_note(data: object, where: str = "note") -> AnswerNote:
    if not isinstance(data, dict) or set(data) != {"id", "points"}:
        raise ValueError(f"{where}: must be an object with exactly id and points")
    if not isinstance(data["id"], str) or not isinstance(data["points"], list):
        raise ValueError(f"{where}: id must be a string and points a list")
    points = []
    for number, item in enumerate(data["points"], start=1):
        label = f"{where} point {number}"
        fields = {"point", "terms", "file", "start", "end", "quote"}
        if not isinstance(item, dict) or set(item) != fields:
            raise ValueError(f"{label}: must have exactly {sorted(fields)}")
        terms = item["terms"]
        valid = (
            isinstance(item["point"], str)
            and item["point"].strip()
            and isinstance(terms, list)
            and 1 <= len(terms) <= 3
            and all(isinstance(t, str) and t.strip() for t in terms)
            and isinstance(item["file"], str)
            and type(item["start"]) is int
            and type(item["end"]) is int
            and isinstance(item["quote"], str)
        )
        if not valid:
            raise ValueError(f"{label}: wrong types, or terms is not 1 to 3 strings")
        points.append(
            KeyPoint(
                point=item["point"].strip(),
                terms=tuple(terms),
                file=item["file"],
                start=item["start"],
                end=item["end"],
                quote=item["quote"],
            )
        )
    if not MIN_POINTS <= len(points) <= MAX_POINTS:
        raise ValueError(f"{where}: {MIN_POINTS} to {MAX_POINTS} points, not {len(points)}")
    return AnswerNote(id=data["id"], points=tuple(points))


def load_notes(path: Path) -> dict[str, AnswerNote]:
    notes: dict[str, AnswerNote] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{path.name}:{number}"
        try:
            data = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{where}: not valid JSON ({error.msg})") from error
        note = parse_note(data, where)
        if note.id in notes:
            raise ValueError(f"{where}: duplicate id {note.id}")
        notes[note.id] = note
    return notes


def verify_point(
    point: KeyPoint,
    root: Path,
    roots: tuple[str, ...] = ROOTS,
    suffixes: tuple[str, ...] = SUFFIXES,
) -> list[str]:
    """What is wrong with a point in the repository at `root`; empty when it checks out."""
    path = PurePosixPath(point.file)
    if (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in point.file
        or path.suffix not in suffixes
        or not point.file.startswith(roots)
    ):
        kinds = " or ".join(suffixes)
        return [f"{point.file!r} is not a {kinds} file under {' or '.join(roots)}"]
    target = root / point.file
    if not target.is_file():
        return [f"{point.file} does not exist"]
    lines = target.read_text(encoding="utf-8").splitlines()
    if not 1 <= point.start <= point.end <= len(lines):
        return [f"{point.file} has {len(lines)} lines, not {point.start}-{point.end}"]
    if point.end - point.start + 1 > MAX_SPAN:
        return [f"{point.file}:{point.start}-{point.end} is more than {MAX_SPAN} lines"]
    cited = lines[point.start - 1 : point.end]
    problems = []
    quote = point.quote
    if len(quote) < MIN_QUOTE or "\n" in quote:
        problems.append("the quote is shorter than 8 characters or has a line break")
    elif not any(quote in line for line in cited):
        problems.append(f"the quote {quote!r} is not in {point.file}:{point.start}-{point.end}")
    text = "\n".join(cited)
    problems += [
        f"the term {term!r} is not in the cited lines" for term in point.terms if term not in text
    ]
    return problems


def verify_note(
    note: AnswerNote,
    root: Path,
    roots: tuple[str, ...] = ROOTS,
    suffixes: tuple[str, ...] = SUFFIXES,
) -> list[str]:
    return [
        f"{note.id} point {number}: {problem}"
        for number, point in enumerate(note.points, start=1)
        for problem in verify_point(point, root, roots, suffixes)
    ]


# --- the share of points an answer mentions ---------------------------------------------------


def _mentions(answer: str, term: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(term)}(?![\w])", answer, re.IGNORECASE) is not None


def points_mentioned(answer: str, note: AnswerNote) -> tuple[bool, ...]:
    """Per point: whether the answer names every one of its terms (case ignored)."""
    return tuple(all(_mentions(answer, term) for term in p.terms) for p in note.points)


def coverage(answer: str, note: AnswerNote) -> float:
    """The share of the key points whose terms the answer mentions (0 to 1)."""
    mentioned = points_mentioned(answer, note)
    return sum(mentioned) / len(mentioned)
