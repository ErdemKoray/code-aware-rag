"""Labelled endpoints, registrations and data access of C# repositories, and how well the extractors
find them (S29).

What is labelled, by whom, in which files, and how a record is compared with a label is in
eval/README.md, committed before anything was labelled.

    python -m coderag.eval.aspnet sample                 # draw the files for data access
    python -m coderag.eval.aspnet development            # may be run as often as it helps
    python -m coderag.eval.aspnet test -o report.md      # once
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from coderag.adapters.contract import FileReading, Links, ReadOptions
from coderag.adapters.records import Binding, DataAccess, Endpoint, Fact, Operation, Ref
from coderag.adapters.registry import CSHARP
from coderag.config import Settings
from coderag.coverage import Tier, cover
from coderag.eval.markdown import table
from coderag.scan import is_test_path

FOLDER = Path("eval/aspnet")
SAMPLE = FOLDER / "sample.json"
CLONES = Path("data/repos")
SETS = {
    "development": ("tempo", "ecommerce", "boilerplate"),
    "test": ("worxforge", "rescuelink", "university"),
}
REVISIONS = {
    "tempo": "df63bad9902d697fdae1e257a8ca97d8f45232e3",
    "ecommerce": "3eb96979dc8ea9d60a9b9f4f69e1ed8f5320c889",
    "boilerplate": "bb587026b95a3d20a0edd2ada288de952fe0104d",
    "worxforge": "f84479e7603990d058ac3ff7edccdb26038ff9cc",
    "rescuelink": "120f6278d41be7c0640043e4d06a8cfe1bbd1a83",
    "university": "34d049b3697ccb5cc11001052a2d440df26df126",
}
MIN_QUOTE = 6


# --- the files -----------------------------------------------------------------------------------

DRAWN = 20  # files of each stratum
LIKELY = re.compile(
    r"\bDbSet<|\.Set<|\bSaveChanges|:\s*\w*DbContext\b|\b_?(?:[a-z]\w*)?(?:[cC]ontext|[dD]b)\.[A-Z]"
)
_MIGRATION = re.compile(r"(?:^|/)migrations/|\.designer\.cs$", re.IGNORECASE)


def code_files(clone: Path) -> list[str]:
    """The C# files the program reads that are neither tests nor migrations."""
    entries = cover(clone, Settings().max_file_size_bytes, "all")
    return sorted(
        entry.path
        for entry in entries
        if entry.tier in (Tier.CODE, Tier.BASIC)
        and entry.path.endswith(".cs")
        and not is_test_path(entry.path)
        and not _MIGRATION.search(entry.path)
    )


def draw(
    repo: str,
    texts: Mapping[str, str],
    count: int = DRAWN,
    *,
    likely: re.Pattern[str] = LIKELY,
    salt: str = "29",
) -> dict[str, Any]:
    """The files of a repository in which data access is labelled: of the files that look like it
    and of the others, those with the smallest hash."""
    strata: dict[str, list[str]] = {"likely": [], "rest": []}
    for path, text in texts.items():
        strata["likely" if likely.search(text) else "rest"].append(path)

    def order(path: str) -> str:
        return hashlib.sha256(f"{salt}:{repo}:{path}".encode()).hexdigest()

    return {
        name: {"files": len(paths), "drawn": sorted(sorted(paths, key=order)[:count])}
        for name, paths in strata.items()
    }


def sample_of(repo: str) -> dict[str, Any]:
    clone = CLONES / repo
    texts = {
        path: (clone / path).read_text(encoding="utf-8", errors="replace")
        for path in code_files(clone)
    }
    return draw(repo, texts)


def load_sample(path: Path = SAMPLE) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


# --- labels --------------------------------------------------------------------------------------

ENDPOINT, REGISTRATION, ACCESS = "endpoint", "registration", "access"
CONCEPTS = (ENDPOINT, REGISTRATION, ACCESS)
KINDS = {
    ENDPOINT: ("endpoint", "conventional"),
    REGISTRATION: ("registration", "scan"),
    ACCESS: ("access", "generic", "declare", "save", "sql"),
}
# What a label of each concept says. The first ones make an answer right, `APART` is only reported.
SAYS = {
    ENDPOINT: ("method", "path", "handler"),
    REGISTRATION: ("key", "provider", "lifetime"),
    ACCESS: ("operation", "entity", "collection"),
}
APART = {ENDPOINT: "handler", REGISTRATION: "lifetime", ACCESS: "collection"}
_LIFETIMES = ("singleton", "scoped", "transient", None)
_OPERATIONS = ("read", "write", "delete")
_PLACE = ("file", "line", "quote", "kind")


@dataclass(frozen=True, slots=True)
class Label:
    concept: str
    file: str
    line: int
    quote: str
    kind: str
    says: tuple[str | None, ...]  # the values of `SAYS`, in its order
    repo: str = ""

    def row(self) -> dict[str, object]:
        return {
            "repo": self.repo,
            "file": self.file,
            "line": self.line,
            "quote": self.quote,
            "kind": self.kind,
            **dict(zip(SAYS[self.concept], self.says, strict=True)),
        }

    @property
    def place(self) -> tuple[str, int, str, tuple[str | None, ...]]:
        return self.file, self.line, self.kind, self.says


def concept_of(kind: object) -> str:
    for concept, kinds in KINDS.items():
        if kind in kinds:
            return concept
    raise ValueError(f"unknown kind {kind!r}")


def parse_label(data: Mapping[str, Any], where: str, repo: str = "") -> Label:
    """A label from its JSON object. Raises ValueError when it is not well formed."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: not an object")
    concept = concept_of(data.get("kind"))
    kind, names = data["kind"], SAYS[concept]
    if set(data) - {"repo"} != {*_PLACE, *names}:
        raise ValueError(f"{where}: must have exactly {[*_PLACE, *names]}")
    if type(data["line"]) is not int or not all(
        isinstance(data[name], str) for name in ("file", "quote")
    ):
        raise ValueError(f"{where}: file and quote are strings, line a whole number")
    says = tuple(data[name] for name in names)
    if not all(value is None or (isinstance(value, str) and value) for value in says):
        raise ValueError(f"{where}: {names} are strings or null")
    first, second, third = says
    if concept == ENDPOINT:
        if first is None or first != first.upper():
            raise ValueError(f"{where}: the method is upper case")
        if second is not None and (not second.startswith("/") or "?" in second):
            raise ValueError(f"{where}: not a path: {second!r}")
        if kind == "conventional" and second is not None:
            raise ValueError(f"{where}: a conventional action has no path")
    elif concept == REGISTRATION:
        if third not in _LIFETIMES:
            raise ValueError(f"{where}: unknown lifetime {third!r}")
        if kind == "scan" and (first or second):
            raise ValueError(f"{where}: a scan names no type")
    else:
        if (kind in ("access", "generic")) != (first in _OPERATIONS):
            raise ValueError(f"{where}: {kind} with the operation {first!r}")
        if kind in ("save", "sql") and second is not None:
            raise ValueError(f"{where}: {kind} names no entity")
    return Label(concept, data["file"], data["line"], data["quote"], kind, says, repo)


def file_of(name: str, concept: str) -> Path:
    return FOLDER / f"{name}_{concept}.jsonl"


def load_labels(path: Path) -> list[Label]:
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    return [
        parse_label(row, f"{path.name} line {number}", row.get("repo", ""))
        for number, row in enumerate(rows, 1)
    ]


def save_labels(labels: Iterable[Label], path: Path) -> None:
    text = "".join(json.dumps(label.row(), ensure_ascii=False) + "\n" for label in labels)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def misplaced(label: Label, clone: Path) -> str | None:
    """What is wrong with the place a label names; None when the quote is on its line."""
    file = clone / label.file
    if not file.is_file():
        return "no such file"
    lines = file.read_text(encoding="utf-8-sig", errors="replace").split("\n")
    if not 1 <= label.line <= len(lines):
        return "no such line"
    if len(label.quote) < MIN_QUOTE or label.quote not in lines[label.line - 1]:
        return "the quote is not on the line"
    return None


# --- scoring -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Found:
    """A record of the adapter, as it is compared with a label."""

    concept: str
    file: str
    start: int
    end: int
    kind: str
    says: tuple[str | None, ...]
    others: tuple[tuple[str | None, ...], ...] = ()  # candidates, each as a whole answer
    open: str | None = None  # why there is no answer, or not all of it


def bare(name: str | None) -> str | None:
    """A type without namespaces, spaces and `?`: `A.B.IRepo<A.User>` is `IRepo<User>`."""
    if name is None:
        return None
    text = re.sub(r"\s+|\?", "", name.replace("global::", ""))
    return re.sub(r"[\w@]+\.(?=[\w@])", "", text)


def normal_path(path: str | None) -> str | None:
    if path is None:
        return None
    return "/" + re.sub(r"(?:\{\})+", "{}", path.partition("?")[0]).strip("/").lower()


def key_of(concept: str, says: Sequence[str | None]) -> tuple[str | None, ...]:
    """The part of an answer that has to be the same."""
    if concept == ENDPOINT:
        return says[0], normal_path(says[1])
    if concept == REGISTRATION:
        return bare(says[0]), bare(says[1])
    return says[0], bare(says[1])


def answers(concept: str, kind: str, says: Sequence[str | None]) -> bool:
    """Whether a label or a record names an answer."""
    if concept == ENDPOINT:
        return kind == "endpoint" and says[1] is not None
    if concept == REGISTRATION:
        return kind == "registration" and (says[0] is not None or says[1] is not None)
    return says[0] is not None or (kind == "declare" and says[1] is not None)


KeyOf = Callable[[str, Sequence[str | None]], tuple[str | None, ...]]
Answers = Callable[[str, str, Sequence[str | None]], bool]


@dataclass(slots=True)
class Score:
    """The counts of one kind in one repository."""

    right: int = 0
    named: int = 0  # records that name an answer
    wanted: int = 0  # labels that name one
    first_right: int = 0  # of the pairs: method, key, operation
    second_right: int = 0  # of the pairs: path, provider, entity
    apart_right: int = 0
    paired: int = 0
    among: int = 0  # wrong, but a candidate is right
    left_open: int = 0
    dropped: int = 0
    unanswered: Counter[str] = field(default_factory=Counter)  # labels without an answer
    reasons: Counter[str] = field(default_factory=Counter)  # why records are open
    errors: list[tuple[str, Label | None, Found | None]] = field(default_factory=list)
    # The same counts by file, for the weighted numbers: file -> [right, named, wanted].
    files: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0, 0]))

    @property
    def precision(self) -> float | None:
        return self.right / self.named if self.named else None

    @property
    def recall(self) -> float | None:
        return self.right / self.wanted if self.wanted else None


def _once(found: Iterable[Found]) -> list[Found]:
    """Uses on one line that say the same are one."""
    seen: dict[object, Found] = {}
    for item in found:
        place: object = (item.concept, item.file, item.start, item.end, item.kind, item.says)
        if item.concept == ACCESS:
            place = (item.file, item.end, item.kind, key_of(ACCESS, item.says))
        seen.setdefault(place, item)
    return list(seen.values())


def pair[L: Label, F: Found](
    labels: Sequence[L], found: Iterable[F], key_of: KeyOf = key_of
) -> tuple[dict[int, F], list[F]]:
    """The record that belongs to each label, by the place of the label in `labels`, and the records
    that are left. Each is used once; among several on the same lines those that say the same go
    together first."""
    free: dict[str, list[F]] = defaultdict(list)
    for item in sorted(found, key=lambda f: (f.file, f.start, f.end)):
        free[item.file].append(item)
    pairs: dict[int, F] = {}

    def same(label: L, item: F) -> bool:
        return key_of(label.concept, label.says) == key_of(item.concept, item.says)

    for exact in (True, False):
        for index, label in enumerate(labels):
            if index in pairs:
                continue
            here = [f for f in free[label.file] if f.start <= label.line <= f.end]
            if exact:
                here = [f for f in here if same(label, f)]
            if here:
                chosen = min(here, key=lambda f: (f.end - f.start, -f.start))
                free[label.file].remove(chosen)
                pairs[index] = chosen
    return pairs, [item for items in free.values() for item in items]


def score(
    labels: Sequence[Label],
    found: Sequence[Found],
    key_of: KeyOf = key_of,
    answers: Answers = answers,
) -> Score:
    """Compare the records of one kind in one repository."""
    result = Score()
    kept = _once(found)
    for item in sorted(kept, key=lambda f: (f.file, f.start, f.end)):
        named = answers(item.concept, item.kind, item.says)
        result.named += named
        result.files[item.file][1] += named
        if item.open is not None:
            result.reasons[item.open] += 1
    pairs, left = pair(labels, kept, key_of)
    for index, label in enumerate(labels):
        item = pairs.get(index)
        if not answers(label.concept, label.kind, label.says):
            state = "nothing" if item is None else "without an answer"
            if item is not None and answers(item.concept, item.kind, item.says):
                state = "with an answer"
                result.errors.append(("answer where there is none", label, item))
            result.unanswered[f"{label.kind}: {state}"] += 1
            continue
        result.wanted += 1
        result.files[label.file][2] += 1
        if item is None:
            result.dropped += 1
            result.errors.append(("dropped", label, None))
        elif not answers(item.concept, item.kind, item.says):
            result.left_open += 1
            result.errors.append(("left open", label, item))
        else:
            wanted, given = key_of(label.concept, label.says), key_of(item.concept, item.says)
            result.paired += 1
            result.first_right += wanted[0] == given[0]
            result.second_right += wanted[1] == given[1]
            result.apart_right += bare(label.says[2]) == bare(item.says[2])
            if wanted == given:
                result.right += 1
                result.files[label.file][0] += 1
                continue
            among = any(key_of(label.concept, other) == wanted for other in item.others)
            result.among += among
            result.errors.append(("among the candidates" if among else "wrong", label, item))
    for item in left:
        if answers(item.concept, item.kind, item.says):
            result.errors.append(("not labelled", None, item))
    return result


def weighted(scores: Mapping[str, Score], sample: Mapping[str, Any]) -> tuple[float, float] | None:
    """Precision and recall when every file counts for all the files of its stratum."""
    total = [0.0, 0.0, 0.0]
    for repo, one in scores.items():
        for stratum in sample[repo].values():
            if not stratum["drawn"]:
                continue
            weight = stratum["files"] / len(stratum["drawn"])
            for path in stratum["drawn"]:
                for place, count in enumerate(one.files.get(path, (0, 0, 0))):
                    total[place] += weight * count
    right, named, wanted = total
    return (right / named, right / wanted) if named and wanted else None


def added(scores: Iterable[Score]) -> Score:
    total = Score()
    for one in scores:
        for entry in fields(Score):
            mine, other = getattr(total, entry.name), getattr(one, entry.name)
            if isinstance(mine, int):
                setattr(total, entry.name, mine + other)
            elif isinstance(mine, Counter):
                mine.update(other)
            elif isinstance(mine, list):
                mine += other
    return total


# --- the report ----------------------------------------------------------------------------------

TITLES = {
    "endpoint": "Endpoints",
    "registration": "Registrations",
    "access": "Data access",
    "generic": "Calls of generic classes",
    "declare": "Declarations of sets",
}
GOALS = {"endpoint": (95, 90), "registration": (95, 90), "access": (90, 80)}
# The kinds that are compared together; `declare` has no operation, so it has a table of its own.
GROUPS = {
    "endpoint": ("endpoint", "conventional"),
    "registration": ("registration", "scan"),
    "access": ("access",),
    "generic": ("generic",),
    "declare": ("declare",),
    "save": ("save",),
    "sql": ("sql",),
}


def rate(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "–"


def _said(says: Sequence[str | None] | None) -> str:
    if says is None:
        return "–"
    return "`" + " · ".join("–" if value is None else value for value in says) + "`"


def score_table(names: Sequence[str], scores: Mapping[str, Score]) -> str:
    """The counts by repository; `names` are the parts of an answer, in their order."""
    rows = []
    for repo, one in [*scores.items(), ("**All**", added(scores.values()))]:
        rows.append(
            [
                repo,
                rate(one.right, one.named),
                rate(one.right, one.wanted),
                *(
                    rate(part, one.paired)
                    for part in (one.first_right, one.second_right, one.apart_right)[: len(names)]
                ),
                str(one.among),
                str(one.left_open),
                str(one.dropped),
            ]
        )
    heads = ["Repository", "Precision", "Recall", *(f"{n.capitalize()} same" for n in names)]
    return table([*heads, "Among candidates", "Left open", "Dropped"], rows)


def render(name: str, scores: Mapping[str, Mapping[str, Score]], sample: Mapping[str, Any]) -> str:
    """The report: `scores` by group, then by repository."""
    parts = [f"# C#: the {name} set", "Made by `python -m coderag.eval.aspnet`; the rule is in"]
    parts[1] += " [eval/README.md](../../../eval/README.md)."
    for group, title in TITLES.items():
        by_repo = scores[group]
        total = added(by_repo.values())
        if not (total.wanted or total.named or total.unanswered):
            continue
        parts.append(f"## {title}")
        if group in GOALS:
            precision, recall = GOALS[group]
            parts.append(f"Goal: precision {precision}%, recall {recall}%.")
        parts.append(score_table(SAYS[concept_of(GROUPS[group][0])], by_repo))
        if group == "access" and (both := weighted(by_repo, sample)) is not None:
            shown = f"precision {100 * both[0]:.0f}%, recall {100 * both[1]:.0f}%"
            parts.append(f"Weighted by the size of the strata: {shown}.")
        if total.unanswered:
            told = ", ".join(f"{what} {n}" for what, n in sorted(total.unanswered.items()))
            parts.append(f"Labels without an answer, and what was given for them: {told}.")
        if total.reasons:
            told = ", ".join(f"`{why}` {n}" for why, n in total.reasons.most_common())
            parts.append(f"Reasons of open records: {told}.")
        if total.errors:
            kinds = Counter(kind for kind, _, _ in total.errors)
            told = ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items()))
            parts.append(f"Errors: {told}.")
            parts.append(error_table(by_repo))
    apart = []
    for group in ("save", "sql"):
        total = added(scores[group].values())
        labels = sum(total.unanswered.values())
        nothing = total.unanswered[f"{group}: nothing"]
        apart.append(f"`{group}`: {labels - nothing} of {labels} labelled places were found")
    parts.append("## Without an answer")
    parts.append("; ".join(apart) + ".")
    return "\n\n".join(parts) + "\n"


def error_table(scores: Mapping[str, Score]) -> str:
    rows = []
    for repo, one in scores.items():
        for kind, label, item in one.errors:
            place = f"{label.file}:{label.line}" if label else ""
            if item is not None and label is None:
                place = f"{item.file}:{item.end}"
            why = item.open if item is not None and item.open else ""
            rows.append(
                [
                    repo,
                    f"`{place}`",
                    kind,
                    _said(label.says if label else None),
                    _said(item.says if item else None),
                    why,
                ]
            )
    return table(["Repository", "Place", "Error", "Label", "Record", "Reason"], rows)


def error_rows(errors: Iterable[tuple[str, Label | None, Found | None]]) -> list[dict[str, Any]]:
    return [
        {
            "kind": kind,
            "label": label.row() if label else None,
            "record": asdict(item) if item else None,
        }
        for kind, label, item in errors
    ]


def score_record(one: Score) -> dict[str, Any]:
    """The numbers and the errors of one score as JSON keeps them."""
    numbers = {entry.name: getattr(one, entry.name) for entry in fields(Score)}
    return {
        **{name: value for name, value in numbers.items() if isinstance(value, int)},
        "unanswered": dict(sorted(one.unanswered.items())),
        "reasons": dict(sorted(one.reasons.items())),
        "errors": error_rows(one.errors),
    }


def record(scores: Mapping[str, Mapping[str, Score]]) -> dict[str, object]:
    return {
        group: {repo: score_record(one) for repo, one in by_repo.items()}
        for group, by_repo in scores.items()
    }


def compare(
    labels: Sequence[Label], found: Sequence[Found], files: Iterable[str]
) -> dict[str, Score]:
    """The scores of one repository by group; `files` are those in which data access is compared."""
    drawn = set(files)
    made = {}
    for group, kinds in GROUPS.items():
        concept = concept_of(kinds[0])
        made[group] = score(
            [x for x in labels if x.kind in kinds],
            [
                x
                for x in found
                if x.concept == concept
                and x.kind in kinds
                and (concept != ACCESS or x.file in drawn)
            ],
        )
    return made


def drawn_files(sample: Mapping[str, Any], repo: str) -> list[str]:
    return [path for stratum in sample[repo].values() for path in stratum["drawn"]]


# --- the records ---------------------------------------------------------------------------------


def _type_name(ref: Ref | None) -> str | None:
    return ref.name if ref is not None else None


def found_of(fact: Fact, symbols: Mapping[str, str]) -> Found | None:
    """A record as it is compared with a label. `symbols` are the names of the definitions."""
    place = fact.location
    where = (place.path, place.start_line, place.end_line)
    if isinstance(fact, Endpoint):
        is_method = fact.handler.resolution != "expression"
        handler = fact.handler.name if is_method else None
        if fact.open == "conventional":
            return Found(
                ENDPOINT, *where, "conventional", (fact.method, None, handler), (), fact.open
            )
        says = (fact.method, fact.path.template, handler)
        others = tuple((fact.method, path.template, handler) for path in fact.candidates)
        return Found(ENDPOINT, *where, "endpoint", says, others, fact.open)
    if isinstance(fact, Binding):
        key, provider = _type_name(fact.key), _type_name(fact.provider)
        kind = "scan" if fact.open == "scan" else "registration"
        ids = fact.provider.candidates if fact.provider is not None else ()
        others = tuple((key, symbols.get(one), fact.lifetime) for one in ids)
        return Found(REGISTRATION, *where, kind, (key, provider, fact.lifetime), others, fact.open)
    if isinstance(fact, DataAccess):
        entity = _type_name(fact.entity)
        others = tuple((fact.operation.value, symbols.get(c), None) for c in fact.candidates)
        if fact.operation is Operation.DECLARE:
            says = (None, entity, fact.collection)
            return Found(ACCESS, *where, "declare", says, others, fact.open)
        if fact.via in ("save", "sql"):
            return Found(ACCESS, *where, fact.via, (None, None, None), (), fact.open)
        kind = "generic" if fact.via == "call" else "access"
        says = (fact.operation.value, entity, fact.collection)
        return Found(ACCESS, *where, kind, says, others, fact.open)
    return None


def links_of(clone: Path) -> tuple[list[FileReading], Links]:
    """The readings of the C# files of a clone and what linking makes of them."""
    settings = Settings()
    options = ReadOptions(settings.max_chunk_bytes, clone)
    readings, configs = [], {}
    for entry in cover(clone, settings.max_file_size_bytes, "all"):
        if CSHARP.configures(entry.path):
            text = (clone / entry.path).read_bytes().decode("utf-8-sig", errors="replace")
            configs[entry.path] = text
        elif CSHARP.claims(entry.path) and entry.tier in (Tier.CODE, Tier.BASIC):
            readings.append(CSHARP.read((clone / entry.path).read_bytes(), entry.path, options))
    links = [CSHARP.link(project) for project in CSHARP.units(readings, configs)]
    return readings, Links(
        references=tuple(r for part in links for r in part.references),
        facts=tuple(fact for part in links for fact in part.facts),
    )


def extracted(repo: str) -> list[Found]:
    """The records of a repository in the files that are labelled."""
    clone = CLONES / repo
    readings, links = links_of(clone)
    symbols = {symbol.id: symbol.name for reading in readings for symbol in reading.symbols}
    kept = set(code_files(clone))
    made = (found_of(fact, symbols) for fact in links.facts if fact.location.path in kept)
    return [one for one in made if one is not None]


def check_revision(repo: str, revisions: Mapping[str, str] = REVISIONS) -> None:
    git = ["git", "-C", str(CLONES / repo), "rev-parse", "HEAD"]
    head = subprocess.run(git, capture_output=True, text=True, check=True).stdout.strip()
    if head != revisions[repo]:
        raise SystemExit(f"{repo} is at {head}, the labels are for {revisions[repo]}")


def measure(name: str) -> tuple[dict[str, dict[str, Score]], dict[str, Any]]:
    """The scores of a set, by group and repository."""
    sample = load_sample()
    labels = [label for concept in CONCEPTS for label in load_labels(file_of(name, concept))]
    scores: dict[str, dict[str, Score]] = {group: {} for group in GROUPS}
    for repo in SETS[name]:
        check_revision(repo)
        own = [label for label in labels if label.repo == repo]
        for group, one in compare(own, extracted(repo), drawn_files(sample, repo)).items():
            scores[group][repo] = one
    return scores, sample


def draw_all() -> int:
    if SAMPLE.exists():
        print(f"{SAMPLE.as_posix()} is there already: it is drawn once", file=sys.stderr)
        return 1
    drawn = {repo: sample_of(repo) for repos in SETS.values() for repo in repos}
    text = json.dumps(drawn, ensure_ascii=False, indent=1) + "\n"
    SAMPLE.write_text(text, encoding="utf-8", newline="\n")
    for repo, strata in drawn.items():
        told = ", ".join(f"{n} {len(s['drawn'])} of {s['files']}" for n, s in strata.items())
        print(f"{repo}: {told}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.aspnet")
    parser.add_argument("what", choices=("sample", *SETS))
    parser.add_argument("-o", "--output", type=Path, help="write the report to this file")
    parser.add_argument("--json", type=Path, help="write the numbers and the errors to this file")
    args = parser.parse_args(argv)
    if args.what == "sample":
        return draw_all()
    if args.output is not None and args.output.exists() and args.what == "test":
        print(f"{args.output.as_posix()} is there already: the test set is measured once")
        return 1
    scores, sample = measure(args.what)
    report = render(args.what, scores, sample)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(record(scores), ensure_ascii=False, indent=1) + "\n"
        args.json.write_text(text, encoding="utf-8", newline="\n")
    if args.output is None:
        print(report)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {args.output.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
