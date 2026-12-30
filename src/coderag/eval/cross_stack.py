"""The cross-stack questions: user flows from the browser to the database (S27).

Every question names the places that explain its flow, by layer (`ui`, `api`, `service`, `data`) and
apart as `required` (without it the chain cannot be told) and `helpful`. This module loads the sets,
checks every place against the clone, and applies the rule for a writer and an auditor who differ.
The rules are in eval/README.md, committed before a question was written.
"""

import json
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from coderag.config import Settings
from coderag.coverage import Tier, cover
from coderag.graph.build import SourceFile, read_masked

REPOS = ("tempo", "openstudy", "bucketwise")
GOLDEN = Path("eval/cross_stack.jsonl")
GOLDEN_NOTES = Path("eval/cross_stack_notes.jsonl")
HELDOUT = Path("eval/cross_stack_heldout.jsonl")
HELDOUT_NOTES = Path("eval/cross_stack_heldout_notes.jsonl")

MANDATORY = 4  # the first questions of a writer: register, login, create, list
WRITTEN, HELD_OUT = 23, 8  # questions for each repository, and how many of them are held out
SEED = 27
MAX_LINES = 60
MIN_QUOTE = 8
MAX_SHARED = 0.75  # of the required places of a question, with any other question
_CODE_NAME = re.compile(r"[a-z][A-Z]|_|/\w|\w\(\)|\.(?:tsx?|jsx?|py|cs|sql)\b")
_PRODUCT_NAMES = ("OpenStudy", "BucketWise", "HealthKit", "iOS", "JavaScript", "GitHub", "and/or")


class Layer(StrEnum):
    UI = "ui"
    API = "api"
    SERVICE = "service"
    DATA = "data"


NEEDED = (Layer.UI, Layer.API, Layer.DATA)  # every question has a required place in each


class Flow(StrEnum):
    REGISTER = "register"
    LOGIN = "login"
    CREATE = "create"
    LIST = "list"
    VIEW = "view"
    UPDATE = "update"
    DELETE = "delete"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Place:
    layer: Layer
    file: str
    symbol: str
    start: int  # 1-based, inclusive
    end: int
    quote: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CrossQuestion:
    id: str
    repo: str
    flow: Flow
    entry: str  # "POST /api/tasks"
    question: str
    required: tuple[Place, ...]
    helpful: tuple[Place, ...] = ()

    @property
    def files(self) -> tuple[str, ...]:
        """The required files, each once."""
        return tuple(dict.fromkeys(place.file for place in self.required))

    def of(self, layer: Layer) -> tuple[Place, ...]:
        return tuple(place for place in self.required if place.layer is layer)


# --- loading ------------------------------------------------------------------------------------


def parse_place(data: object, where: str) -> Place:
    fields = {"layer", "file", "symbol", "start", "end", "quote"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError(f"{where}: a place has exactly {sorted(fields)}")
    if not all(isinstance(data[key], str) for key in ("layer", "file", "symbol", "quote")):
        raise ValueError(f"{where}: layer, file, symbol and quote are strings")
    if not all(type(data[key]) is int for key in ("start", "end")):
        raise ValueError(f"{where}: start and end are whole numbers")
    try:
        layer = Layer(data["layer"])
    except ValueError:
        raise ValueError(f"{where}: no layer {data['layer']!r}") from None
    return Place(
        layer, data["file"], data["symbol"].strip(), data["start"], data["end"], data["quote"]
    )


def parse_places(data: object, where: str) -> tuple[Place, ...]:
    if not isinstance(data, list):
        raise ValueError(f"{where}: must be a list of places")
    return tuple(parse_place(item, f"{where} {n}") for n, item in enumerate(data, start=1))


def parse_question(data: object, where: str = "question") -> CrossQuestion:
    fields = {"id", "repo", "flow", "entry", "question", "required", "helpful"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError(f"{where}: must have exactly {sorted(fields)}")
    if data["repo"] not in REPOS:
        raise ValueError(f"{where}: no repository {data['repo']!r}")
    return CrossQuestion(
        id=data["id"],
        repo=data["repo"],
        flow=Flow(data["flow"]),
        entry=data["entry"],
        question=data["question"].strip(),
        required=parse_places(data["required"], f"{where} required"),
        helpful=parse_places(data["helpful"], f"{where} helpful"),
    )


def question_to_data(question: CrossQuestion) -> dict[str, Any]:
    def places(found: Iterable[Place]) -> list[dict[str, Any]]:
        return [
            {
                "layer": place.layer.value,
                "file": place.file,
                "symbol": place.symbol,
                "start": place.start,
                "end": place.end,
                "quote": place.quote,
            }
            for place in found
        ]

    return {
        "id": question.id,
        "repo": question.repo,
        "flow": question.flow.value,
        "entry": question.entry,
        "question": question.question,
        "required": places(question.required),
        "helpful": places(question.helpful),
    }


def load_cross(path: Path) -> list[CrossQuestion]:
    questions = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            questions.append(parse_question(json.loads(line), f"{path.name}:{number}"))
    ids = [question.id for question in questions]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path.name}: an id is there twice")
    return questions


# --- checking against the clone -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Indexed:
    """The files a question may expect, as the index sees them (secrets masked)."""

    files: Mapping[str, SourceFile]
    tiers: Mapping[str, Tier]  # code and basic are searched by default, sections on request

    def lines(self, path: str) -> list[str]:
        return self.files[path].source.decode("utf-8", errors="replace").splitlines()


def indexed_files(root: Path, settings: Settings) -> Indexed:
    wanted = (Tier.CODE, Tier.BASIC, Tier.SECTIONS)
    tiers = {
        entry.path: entry.tier
        for entry in cover(root, settings.max_file_size_bytes, "all")
        if entry.tier in wanted
    }
    read = read_masked(root, tiers, settings.max_chunk_bytes)
    files = {path: file for path, file in read.items() if file is not None}
    return Indexed(files, {path: tiers[path] for path in files})


def _names_around(file: SourceFile, start: int, end: int) -> set[str]:
    names: set[str] = set()
    for chunk in file.chunks:
        if chunk.start_line <= end and start <= chunk.end_line:
            names.update((chunk.qualname or "").split("."))
            names.update(part for name in chunk.defined_names for part in name.split("."))
    for symbol in file.reading.symbols:
        if symbol.start_line <= end and start <= symbol.end_line:
            names.update(symbol.qualname.split("."))
    return names


def verify_place(place: Place, indexed: Indexed) -> list[str]:
    """What is wrong with a place; empty when it checks out."""
    path = PurePosixPath(place.file)
    if path.is_absolute() or ".." in path.parts or "\\" in place.file:
        return [f"{place.file!r} is not a relative path with '/'"]
    if place.file not in indexed.files:
        return [f"{place.file} is not an indexed file"]
    lines = indexed.lines(place.file)
    if not 1 <= place.start <= place.end <= len(lines):
        return [f"{place.file} has {len(lines)} lines, not {place.start}-{place.end}"]
    problems = []
    if place.end - place.start + 1 > MAX_LINES:
        problems.append(f"{place.file}:{place.start}-{place.end} is more than {MAX_LINES} lines")
    cited = lines[place.start - 1 : place.end]
    if len(place.quote) < MIN_QUOTE or not any(place.quote in line for line in cited):
        problems.append(
            f"the quote {place.quote!r} is not in {place.file}:{place.start}-{place.end}"
        )
    name = re.split(r"[.:# ]+", place.symbol)[-1] if place.symbol else ""
    around = _names_around(indexed.files[place.file], place.start, place.end)
    if not name or (name not in around and not any(name in line for line in cited)):
        problems.append(f"{place.symbol!r} is not a name at {place.file}:{place.start}-{place.end}")
    return problems


def code_names(question: str) -> list[str]:
    """What in a question looks like a name from the code."""
    text = question
    for name in _PRODUCT_NAMES:
        text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    return [word for word in text.split() if _CODE_NAME.search(word)]


def verify_cross(question: CrossQuestion, indexed: Indexed) -> list[str]:
    """Problems of a question in its repository; empty when everything checks out."""
    problems = [p for place in (*question.required, *question.helpful) for p in _of(place, indexed)]
    if "\n" in question.question or len(question.question) < 15:
        problems.append("the question must be one line of at least 15 characters")
    if found := code_names(question.question):
        problems.append(f"the question names code: {', '.join(found)}")
    if not re.fullmatch(r"[A-Z]+ /\S*", question.entry):
        problems.append(f"the entry {question.entry!r} is not 'METHOD /path'")
    for layer in NEEDED:
        if not question.of(layer):
            problems.append(f"no required place in {layer.value}")
    both = set(question.files) & {place.file for place in question.helpful}
    if both:
        problems.append(f"required and helpful at once: {', '.join(sorted(both))}")
    for places in (question.required, question.helpful):
        keys = [(place.file, place.layer) for place in places]
        if len(set(keys)) != len(keys):
            problems.append("a file has two places in one layer")
    return [f"{question.id}: {problem}" for problem in problems]


def _of(place: Place, indexed: Indexed) -> list[str]:
    return verify_place(place, indexed)


def same_entry(entry: str) -> str:
    """An entry as compared: the names of its variables do not matter."""
    method, _, path = entry.partition(" ")
    template = re.sub(r"\{[^}]*\}|:[A-Za-z_]\w*|<[^>]*>", "{}", path.partition("?")[0])
    return f"{method.upper()} {template.rstrip('/').lower()}"


def repeated(questions: Sequence[CrossQuestion]) -> list[str]:
    """Pairs of questions of one repository that ask about the same flow."""
    problems = []
    for index, one in enumerate(questions):
        for other in questions[index + 1 :]:
            if one.repo != other.repo:
                continue
            if same_entry(one.entry) == same_entry(other.entry):
                problems.append(f"{one.id} and {other.id} go through {one.entry}")
            mine = {(place.file, place.symbol) for place in one.required}
            theirs = {(place.file, place.symbol) for place in other.required}
            shared = len(mine & theirs) / min(len(mine), len(theirs))
            if shared >= MAX_SHARED:
                problems.append(f"{one.id} and {other.id} share {shared:.0%} of their places")
    return problems


def held_out_slots(repos: Sequence[str] = REPOS) -> dict[str, frozenset[int]]:
    """Which of the questions 1 to 23 of each writer are held out: drawn, never the first four."""
    draw = random.Random(SEED)
    free = range(MANDATORY + 1, WRITTEN + 1)
    return {repo: frozenset(draw.sample(free, HELD_OUT)) for repo in repos}


# --- when the writer and the auditor differ ------------------------------------------------------


class Role(StrEnum):
    REQUIRED = "required"
    HELPFUL = "helpful"
    NEITHER = "neither"


@dataclass(frozen=True, slots=True)
class Opinion:
    """What one of them says a question needs."""

    required: tuple[Place, ...]
    helpful: tuple[Place, ...] = ()

    def role(self, file: str) -> Role:
        if any(place.file == file for place in self.required):
            return Role.REQUIRED
        return Role.HELPFUL if any(p.file == file for p in self.helpful) else Role.NEITHER

    def places(self, file: str) -> tuple[Place, ...]:
        return tuple(p for p in (*self.required, *self.helpful) if p.file == file)

    def layers(self, file: str) -> frozenset[Layer]:
        return frozenset(place.layer for place in self.places(file))


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the arbiter says about one file."""

    role: Role
    layers: frozenset[Layer]


def files_of(*opinions: Opinion) -> list[str]:
    return list(
        dict.fromkeys(
            p.file for o in opinions for places in (o.required, o.helpful) for p in places
        )
    )


def called_required(writer: Opinion, auditor: Opinion) -> list[str]:
    return [
        f for f in files_of(writer, auditor) if Role.REQUIRED in (writer.role(f), auditor.role(f))
    ]


def differing(writer: Opinion, auditor: Opinion) -> list[str]:
    """The files exactly one of the two calls required."""
    return [
        file
        for file in called_required(writer, auditor)
        if writer.role(file) is not auditor.role(file)
    ]


def to_arbiter(writer: Opinion, auditor: Opinion) -> list[str]:
    """The files the arbiter is asked about: those that differ, and the files both call required
    but put into different layers."""
    apart = set(differing(writer, auditor))
    return [
        file
        for file in called_required(writer, auditor)
        if file in apart or writer.layers(file) != auditor.layers(file)
    ]


def _placed(file: str, layer: Layer, writer: Opinion, auditor: Opinion) -> Place:
    """The lines of a file in a layer: the writer's when it has them, otherwise the auditor's."""
    found = (*writer.places(file), *auditor.places(file))
    exact = [place for place in found if place.layer is layer]
    return exact[0] if exact else replace(found[0], layer=layer)


def reconcile(writer: Opinion, auditor: Opinion, arbiter: Mapping[str, Verdict]) -> Opinion:
    """The decision, file by file, by the majority of the three (eval/README.md)."""
    required: list[Place] = []
    helpful: list[Place] = []
    for file in files_of(writer, auditor):
        roles = [writer.role(file), auditor.role(file)]
        layers = [writer.layers(file), auditor.layers(file)]
        verdict = arbiter.get(file)
        if verdict is not None:
            roles.append(verdict.role)
            layers.append(verdict.layers)
        elif file in to_arbiter(writer, auditor):
            raise ValueError(f"the arbiter was not asked about {file}")
        if roles.count(Role.REQUIRED) >= 2:
            into = required
        elif Role.REQUIRED not in roles[:2] or 3 - roles.count(Role.NEITHER) >= 2:
            into = helpful  # nobody called it required, or two of the three name it
        else:
            continue
        chosen = [layer for layer in Layer if sum(layer in found for found in layers) >= 2]
        if not chosen:
            named = layers[0] or layers[1]
            chosen = [layer for layer in Layer if layer in named]
        into += [_placed(file, layer, writer, auditor) for layer in chosen]
    return Opinion(tuple(required), tuple(helpful))


def misunderstood(writer: Opinion, auditor: Opinion) -> bool:
    """Whether the two followed different flows: no required file in common in `ui`, or in `api`."""

    def files(opinion: Opinion, layer: Layer) -> set[str]:
        return {place.file for place in opinion.required if place.layer is layer}

    return any(not files(writer, layer) & files(auditor, layer) for layer in (Layer.UI, Layer.API))


def incomplete(decided: Opinion) -> list[Layer]:
    """The layers a question needs and has no required place in."""
    return [layer for layer in NEEDED if not any(p.layer is layer for p in decided.required)]
