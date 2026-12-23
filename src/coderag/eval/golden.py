"""The golden set: questions about a codebase, each with the places that answer it (S05).

One JSON object per line in eval/golden.jsonl. The schema is described in eval/README.md;
this module loads it strictly and checks every expected file, symbol and line range against
the repository itself.
"""

import ast
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

_FIELDS = frozenset(
    {"id", "question", "type", "expected_files", "expected_symbols", "expected_lines", "note"}
)
_REQUIRED = frozenset({"id", "question", "type", "expected_files", "expected_symbols"})


class QuestionType(StrEnum):
    DEFINITION = "definition"  # where is X defined
    HOW_IT_WORKS = "how_it_works"  # how does X work
    FLOW = "flow"  # follow a request, a call or a value through the code
    DEPENDENCIES = "dependencies"  # which dependencies an endpoint has, how they are declared
    MULTI_FILE = "multi_file"  # the answer is spread over several files


@dataclass(frozen=True, slots=True, kw_only=True)
class LineRange:
    file: str
    start: int  # 1-based, inclusive
    end: int


@dataclass(frozen=True, slots=True, kw_only=True)
class GoldenQuestion:
    id: str
    question: str
    type: QuestionType
    expected_files: tuple[str, ...]
    expected_symbols: tuple[str, ...]  # "path/to/file.py::Qualified.name"
    expected_lines: tuple[LineRange, ...] = ()
    note: str = ""

    def __post_init__(self) -> None:
        if not self.id or not self.id.strip():
            raise ValueError("id must not be empty")
        if len(self.question.strip()) < 15 or "\n" in self.question:
            raise ValueError(f"{self.id}: question must be one line of at least 15 characters")
        if ".py" in self.question:
            raise ValueError(f"{self.id}: the question must not name a file")
        if not self.expected_files:
            raise ValueError(f"{self.id}: expected_files must not be empty")
        if len(set(self.expected_files)) != len(self.expected_files):
            raise ValueError(f"{self.id}: expected_files has a duplicate")
        for file in self.expected_files:
            path = PurePosixPath(file)
            if path.is_absolute() or ".." in path.parts or "\\" in file or path.suffix != ".py":
                raise ValueError(f"{self.id}: {file!r} is not a relative .py path with '/'")
        if self.type is QuestionType.MULTI_FILE and len(self.expected_files) < 2:
            raise ValueError(f"{self.id}: a multi_file question needs at least two files")
        if not self.expected_symbols:
            raise ValueError(f"{self.id}: expected_symbols must not be empty")
        if len(set(self.expected_symbols)) != len(self.expected_symbols):
            raise ValueError(f"{self.id}: expected_symbols has a duplicate")
        for symbol in self.expected_symbols:
            file, separator, name = symbol.partition("::")
            if not separator or not name or file not in self.expected_files:
                raise ValueError(
                    f"{self.id}: symbol {symbol!r} must be 'file::name' "
                    "with a file of expected_files"
                )
        for lines in self.expected_lines:
            if lines.file not in self.expected_files:
                raise ValueError(f"{self.id}: lines of {lines.file!r}, which is not expected")
            if not 1 <= lines.start <= lines.end:
                raise ValueError(f"{self.id}: invalid line range {lines.start}-{lines.end}")


def _strings(value: Any, field: str, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{where}: {field} must be a list of strings")
    return tuple(value)


def parse_question(data: object, where: str = "question") -> GoldenQuestion:
    """Build a question from decoded JSON; raises ValueError with a message that says where."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: must be a JSON object")
    unknown = set(data) - _FIELDS
    missing = _REQUIRED - set(data)
    if unknown:
        raise ValueError(f"{where}: unknown field(s) {sorted(unknown)}")
    if missing:
        raise ValueError(f"{where}: missing field(s) {sorted(missing)}")
    for field in ("id", "question", "type", "note"):
        if field in data and not isinstance(data[field], str):
            raise ValueError(f"{where}: {field} must be a string")
    try:
        kind = QuestionType(data["type"])
    except ValueError:
        allowed = [kind.value for kind in QuestionType]
        raise ValueError(f"{where}: type must be one of {allowed}") from None
    lines = []
    raw_lines = data.get("expected_lines", [])
    if not isinstance(raw_lines, list):
        raise ValueError(f"{where}: expected_lines must be a list")
    for item in raw_lines:
        valid = (
            isinstance(item, dict)
            and set(item) == {"file", "start", "end"}
            and isinstance(item["file"], str)
            and all(type(item[key]) is int for key in ("start", "end"))
        )
        if not valid:
            raise ValueError(f"{where}: each expected_lines item is {{file, start, end}}")
        lines.append(LineRange(file=item["file"], start=item["start"], end=item["end"]))
    return GoldenQuestion(
        id=data["id"],
        question=data["question"],
        type=kind,
        expected_files=_strings(data["expected_files"], "expected_files", where),
        expected_symbols=_strings(data["expected_symbols"], "expected_symbols", where),
        expected_lines=tuple(lines),
        note=data.get("note", ""),
    )


def load_golden(path: Path) -> list[GoldenQuestion]:
    """Read a golden set (JSON lines, blank lines ignored); ids must be unique."""
    questions: list[GoldenQuestion] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{path.name}:{number}"
        try:
            data = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{where}: not valid JSON ({error.msg})") from error
        questions.append(parse_question(data, where))
    ids = [question.id for question in questions]
    if len(set(ids)) != len(ids):
        raise ValueError(
            f"{path.name}: duplicate id {sorted({i for i in ids if ids.count(i) > 1})}"
        )
    return questions


# --- checking a question against the repository --------------------------------------------


def _targets(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Tuple | ast.List):
        return [name for element in node.elts for name in _targets(element)]
    return []


def symbol_spans(source: bytes) -> dict[str, tuple[int, int]]:
    """Qualified name -> (first line, last line) of what a file defines, from Python's parser.

    Functions, classes and methods at module level or in a class body (the line range starts at
    the first decorator), and names assigned at module level.
    """
    tree = ast.parse(source)
    spans: dict[str, tuple[int, int]] = {}
    stack: list[tuple[str, ast.AST]] = [("", tree)]
    while stack:
        prefix, parent = stack.pop()
        for node in ast.iter_child_nodes(parent):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                spans[f"{prefix}{node.name}"] = (first, node.end_lineno or node.lineno)
                if isinstance(node, ast.ClassDef):
                    stack.append((f"{prefix}{node.name}.", node))
            elif not prefix and isinstance(node, ast.Assign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for name in (name for target in targets for name in _targets(target)):
                    spans[name] = (node.lineno, node.end_lineno or node.lineno)
    return spans


def verify_question(question: GoldenQuestion, root: Path, indexed: frozenset[str]) -> list[str]:
    """Problems of a question in the repository at root; empty when everything checks out.

    indexed is the set of files the index will contain: an answer outside it can never be found.
    """
    problems: list[str] = []
    sources: dict[str, bytes] = {}
    for file in question.expected_files:
        if file not in indexed:
            problems.append(f"{question.id}: {file} is not an indexed file of the repository")
            continue
        sources[file] = (root / file).read_bytes()
    spans: dict[str, dict[str, tuple[int, int]]] = {}
    for file, source in sources.items():
        try:
            spans[file] = symbol_spans(source)
        except SyntaxError as error:
            problems.append(f"{question.id}: {file} does not parse ({error.msg})")
    for symbol in question.expected_symbols:
        file, _, name = symbol.partition("::")
        if file in spans and name not in spans[file]:
            problems.append(f"{question.id}: {file} defines no {name!r}")
    for lines in question.expected_lines:
        if lines.file not in sources:
            continue
        count = len(sources[lines.file].split(b"\n"))
        if lines.end > count:
            problems.append(f"{question.id}: {lines.file} has {count} lines, not {lines.end}")
            continue
        wanted = [
            spans[lines.file][name]
            for file, _, name in (s.partition("::") for s in question.expected_symbols)
            if file == lines.file and name in spans.get(lines.file, {})
        ]
        if wanted and not any(a <= lines.end and lines.start <= b for a, b in wanted):
            problems.append(
                f"{question.id}: lines {lines.file}:{lines.start}-{lines.end} "
                "touch none of the expected symbols of that file"
            )
    return problems
