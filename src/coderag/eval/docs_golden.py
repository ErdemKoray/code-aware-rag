"""The documentation golden set: questions the Markdown of a repository answers (S23).

One JSON object per line in eval/docs.jsonl (the schema is in eval/README.md). A question belongs
to one repository and names the sections that answer it, each as a file and the text of its
heading. This module loads the set strictly and checks every section against the repository.
"""

import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from coderag.parsing.markdown import sections

_FIELDS = frozenset({"id", "repo", "type", "question", "expected", "note"})
_REQUIRED = _FIELDS - {"note"}
TYPES = ("install", "architecture")


@dataclass(frozen=True, slots=True)
class ExpectedSection:
    file: str  # relative to the repository root, "/" separated
    heading: str  # as written after the `#` marks


@dataclass(frozen=True, slots=True, kw_only=True)
class DocQuestion:
    id: str
    repo: str
    type: str
    question: str
    expected: tuple[ExpectedSection, ...]
    note: str = ""

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("id must not be empty")
        if len(self.question.strip()) < 15 or "\n" in self.question:
            raise ValueError(f"{self.id}: question must be one line of at least 15 characters")
        if ".md" in self.question:
            raise ValueError(f"{self.id}: the question must not name a file")
        if self.type not in TYPES:
            raise ValueError(f"{self.id}: type must be one of {list(TYPES)}")
        if not self.expected:
            raise ValueError(f"{self.id}: expected must not be empty")
        for section in self.expected:
            path = PurePosixPath(section.file)
            if path.is_absolute() or ".." in path.parts or "\\" in section.file:
                raise ValueError(f"{self.id}: {section.file!r} is not a relative path with '/'")
            if path.suffix != ".md":
                raise ValueError(f"{self.id}: {section.file!r} is not a Markdown file")

    @property
    def expected_files(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(section.file for section in self.expected))


def load_docs_golden(path: Path) -> list[DocQuestion]:
    """Read the set (JSON lines, blank lines ignored); ids must be unique."""
    questions: list[DocQuestion] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{path.name}:{number}"
        data = json.loads(line)
        if not isinstance(data, dict) or set(data) - _FIELDS or _REQUIRED - set(data):
            raise ValueError(f"{where}: the fields are {sorted(_FIELDS)}")
        expected = tuple(ExpectedSection(**item) for item in data.pop("expected"))
        questions.append(DocQuestion(expected=expected, **data))
    ids = [question.id for question in questions]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path.name}: duplicate id")
    return questions


def section_ranges(question: DocQuestion, root: Path) -> list[tuple[str, int, int]]:
    """(file, first line, last line) of every expected section; ValueError when a file or a
    heading is not there, or a heading is there twice."""
    found: list[tuple[str, int, int]] = []
    for wanted in question.expected:
        file = root / wanted.file
        if not file.is_file():
            raise ValueError(f"{question.id}: there is no file {wanted.file}")
        matches = [
            section
            for section in sections(file.read_text(encoding="utf-8"))
            if section.heading is not None and section.heading.raw == wanted.heading
        ]
        if len(matches) != 1:
            raise ValueError(
                f"{question.id}: {wanted.file} has {len(matches)} headings {wanted.heading!r}"
            )
        found.append((wanted.file, matches[0].start_line, matches[0].end_line))
    return found
