"""Labelled calls of an API with the endpoints that answer them, whole paths of FastAPI and tables
in SQL, and how well the extractors and the linker find them (S30).

What is labelled, by whom, in which files, and how a record is compared with a label is in
eval/README.md, committed before anything was labelled.

    python -m coderag.eval.links sample                 # draw the files for SQL
"""

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.coverage import Tier, cover
from coderag.eval import aspnet
from coderag.eval.aspnet import CLONES, draw, normal_path, pair
from coderag.scan import is_test_path

FOLDER = Path("eval/links")
SAMPLE = FOLDER / "sample.json"
CALL, ENDPOINT, SQL = "call", "endpoint", "sql"
CONCEPTS = (CALL, ENDPOINT, SQL)
DEVELOPMENT, TEST, GOLDEN = "development", "test", "golden"
# set -> concept -> the repositories it is labelled in. In `golden` only the endpoint that answers
# is labelled, for the calls the extractor gives.
SETS: dict[str, dict[str, tuple[str, ...]]] = {
    DEVELOPMENT: {ENDPOINT: ("openstudy",), SQL: ("openstudy", "bucketwise")},
    TEST: {
        CALL: ("shop-pulse", "financetracker", "netshield"),
        ENDPOINT: ("shop-pulse", "netshield"),
        SQL: ("shop-pulse", "netshield"),
    },
    GOLDEN: {CALL: ("tempo", "openstudy")},
}
REVISIONS = {
    "tempo": "df63bad9902d697fdae1e257a8ca97d8f45232e3",
    "openstudy": "e1d73643ef723b9bccfc0b2d3e3707b5cabf49ba",
    "bucketwise": "27ff33ad401dd8d2c565cf4f6009f418e512cb76",
    "shop-pulse": "a3a080b089f158e0d14de4af1c26874cafe5f3c8",
    "financetracker": "89bf86f5f98b71dc01d68cebb9aa0ecaac81c745",
    "netshield": "963aaf4a9a17cf49c952e483c687d950f95c2c03",
}


# --- the files for SQL ----------------------------------------------------------------------------

_LANGUAGES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
# Something like a statement: `from` is followed by a name, not by the quoted module of an import.
LIKELY_SQL = re.compile(
    r"\bselect\b[^;]{1,600}?\bfrom\s+[\w`\[{$]"
    r"|\binsert\s+(?:or\s+\w+\s+)?into\s"
    r"|\bupdate\s+\S+\s+set\b"
    r"|\bdelete\s+from\s"
    r"|\btruncate\s+(?:table\s)?\s*[\w`\[{$]",
    re.IGNORECASE,
)
_MIGRATION = re.compile(r"(?:^|/)(?:migrations?|alembic|versions)/", re.IGNORECASE)


def code_files(clone: Path) -> list[str]:
    """The files that can hold SQL as text and are neither tests nor migrations."""
    return sorted(
        entry.path
        for entry in cover(clone, Settings().max_file_size_bytes, "all")
        if entry.tier in (Tier.CODE, Tier.BASIC)
        and entry.path.endswith(_LANGUAGES)
        and not is_test_path(entry.path)
        and not _MIGRATION.search(entry.path)
    )


def sample_of(repo: str) -> dict[str, Any]:
    clone = CLONES / repo
    texts = {
        path: (clone / path).read_text(encoding="utf-8", errors="replace")
        for path in code_files(clone)
    }
    return draw(repo, texts, likely=LIKELY_SQL, salt="30")


def load_sample() -> dict[str, Any]:
    return aspnet.load_sample(SAMPLE)


# --- labels ---------------------------------------------------------------------------------------

KINDS = {CALL: ("call", "wrapper"), ENDPOINT: ("endpoint", "unserved"), SQL: ("sql",)}
# What a label says: the first two make an answer right, the third is only reported.
SAYS = {
    CALL: ("method", "path", "host"),
    ENDPOINT: ("method", "path", "handler"),
    SQL: ("operation", "table"),
}
# Of a call beside its address: other addresses, the endpoints that answer, or why there is none.
_LINK = ("others", "endpoints", "why")
WHY = ("external", "missing", "unknown")
_OPERATIONS = ("read", "write", "delete")
_PLACE = ("file", "line", "quote", "kind")
Place = tuple[str, int]


@dataclass(frozen=True, slots=True)
class Label(aspnet.Label):
    others: tuple[str, ...] = ()  # "METHOD /path"
    endpoints: tuple[Place, ...] = ()
    why: str | None = None

    def row(self) -> dict[str, object]:
        names = SAYS[self.concept]
        row: dict[str, object] = {
            "repo": self.repo,
            "file": self.file,
            "line": self.line,
            "quote": self.quote,
            "kind": self.kind,
            **dict(zip(names, self.says, strict=False)),
        }
        if self.concept == CALL:
            row["others"] = list(self.others)
            row["endpoints"] = [{"file": file, "line": line} for file, line in self.endpoints]
            row["why"] = self.why
        return row


def concept_of(kind: object) -> str:
    for concept, kinds in KINDS.items():
        if kind in kinds:
            return concept
    raise ValueError(f"unknown kind {kind!r}")


def names_of(concept: str) -> tuple[str, ...]:
    """The fields of a label beside its place."""
    return (*SAYS[concept], *(_LINK if concept == CALL else ()))


def _path(value: str | None, where: str) -> None:
    if value is not None and (not value.startswith("/") or "?" in value or "$" in value):
        raise ValueError(f"{where}: not a path: {value!r}")


def parse_places(value: object, where: str) -> tuple[Place, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{where}: endpoints is a list")
    places = []
    for one in value:
        if not isinstance(one, dict) or set(one) != {"file", "line"}:
            raise ValueError(f"{where}: an endpoint has a file and a line")
        if not isinstance(one["file"], str) or type(one["line"]) is not int:
            raise ValueError(f"{where}: an endpoint has a file and a line")
        places.append((one["file"], one["line"]))
    return tuple(places)


def parse_label(data: Mapping[str, Any], where: str, repo: str = "") -> Label:
    """A label from its JSON object. Raises ValueError when it is not well formed."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: not an object")
    kind = data.get("kind")
    concept = concept_of(kind)
    if set(data) - {"repo"} != {*_PLACE, *names_of(concept)}:
        raise ValueError(f"{where}: must have exactly {[*_PLACE, *names_of(concept)]}")
    if type(data["line"]) is not int or not all(
        isinstance(data[name], str) for name in ("file", "quote")
    ):
        raise ValueError(f"{where}: file and quote are strings, line a whole number")
    says = tuple(data[name] for name in SAYS[concept])
    if not all(value is None or (isinstance(value, str) and value) for value in says):
        raise ValueError(f"{where}: {SAYS[concept]} are strings or null")
    if concept == SQL:
        if says[0] not in _OPERATIONS:
            raise ValueError(f"{where}: unknown operation {says[0]!r}")
        return Label(SQL, data["file"], data["line"], data["quote"], "sql", (*says, None), repo)
    method, path, _ = says
    if method is not None and method != method.upper():
        raise ValueError(f"{where}: the method is upper case")
    _path(path, where)
    base = (concept, data["file"], data["line"], data["quote"], str(kind), says, repo)
    if concept == ENDPOINT:
        if method is None:
            raise ValueError(f"{where}: an endpoint has a method")
        return Label(*base)
    others, why = data["others"], data["why"]
    if not isinstance(others, list) or not all(isinstance(one, str) for one in others):
        raise ValueError(f"{where}: others is a list of strings")
    for one in others:
        _path(one.partition(" ")[2], where)
    endpoints = parse_places(data["endpoints"], where)
    if (why is None) != bool(endpoints) or why not in (None, *WHY):
        raise ValueError(f"{where}: either endpoints or one of {WHY}")
    if kind == "wrapper" and (path is not None or endpoints or others):
        raise ValueError(f"{where}: a wrapper has no path and no endpoint")
    return Label(*base, tuple(others), endpoints, why)


def file_of(name: str, concept: str) -> Path:
    return FOLDER / f"{name}_{concept}.jsonl"


def load_labels(path: Path) -> list[Label]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [
        parse_label(row, f"{path.name} line {number}", row.get("repo", ""))
        for number, row in enumerate(rows, 1)
    ]


def save_labels(labels: Iterable[Label], path: Path) -> None:
    aspnet.save_labels(labels, path)


def misplaced(label: Label, clone: Path) -> str | None:
    """What is wrong with the places a label names; None when they are there."""
    why = aspnet.misplaced(label, clone)
    if why is not None:
        return why
    for file, line in label.endpoints:
        if not (clone / file).is_file():
            return "no such file of an endpoint"
        text = (clone / file).read_text(encoding="utf-8-sig", errors="replace")
        if not 1 <= line <= text.count("\n") + 1:
            return "no such line of an endpoint"
    return None


# --- scoring --------------------------------------------------------------------------------------

MATCHED, AMBIGUOUS, UNMATCHED = "matched", "ambiguous", "unmatched"
Lines = tuple[str, int, int]


@dataclass(frozen=True, slots=True)
class Found(aspnet.Found):
    """A record as it is compared with a label; of a call also what the linker says."""

    status: str = UNMATCHED
    links: tuple[Lines, ...] = ()  # the endpoints of a matched call
    candidates: tuple[Lines, ...] = ()  # those of an ambiguous one
    reason: str | None = None


def key_of(concept: str, says: Sequence[str | None]) -> tuple[str | None, ...]:
    """The part of an answer that has to be the same."""
    if concept == SQL:
        table = says[1]
        return says[0], None if table is None else re.sub(r'["`\[\]]', "", table).lower()
    return says[0], normal_path(says[1])


def answers(concept: str, kind: str, says: Sequence[str | None]) -> bool:
    """Whether a label or a record names an answer."""
    return kind == KINDS[concept][0] and says[1] is not None


def score(labels: Sequence[Label], found: Sequence[Found]) -> aspnet.Score:
    return aspnet.score(labels, found, key_of, answers)


@dataclass(slots=True)
class LinkScore:
    """How the links of one repository compare with the labels. The unit is one call and one of its
    endpoints."""

    given: int = 0  # links of calls that are matched
    wrong: int = 0  # of these, those no label has
    labelled: int = 0
    found: int = 0  # labelled links that a matched call has
    addressed: int = 0  # labelled links of calls whose method and path are right
    found_addressed: int = 0
    ambiguous: int = 0  # calls
    among: int = 0  # of these, those with a labelled endpoint among the candidates
    said: Counter[tuple[str, str]] = field(default_factory=Counter)  # label, record
    errors: list[tuple[str, Label | None, Found | None]] = field(default_factory=list)

    @property
    def wrong_rate(self) -> float | None:
        return self.wrong / self.given if self.given else None

    @property
    def recall(self) -> float | None:
        return self.found / self.labelled if self.labelled else None


def _holds(lines: Lines, place: Place) -> bool:
    return lines[0] == place[0] and lines[1] <= place[1] <= lines[2]


def _said(item: Found | None) -> str:
    if item is None:
        return "nothing"
    return f"{item.status}: {item.reason}" if item.reason else item.status


def score_links(labels: Sequence[Label], found: Sequence[Found]) -> LinkScore:
    """Compare what the linker says about each call with the endpoints of its label."""
    result = LinkScore()
    pairs, left = pair(labels, found, key_of)
    for index, label in enumerate(labels):
        item = pairs.get(index)
        links = item.links if item is not None and item.status == MATCHED else ()
        hit = [place for place in label.endpoints if any(_holds(one, place) for one in links)]
        wrong = [one for one in links if not any(_holds(one, p) for p in label.endpoints)]
        result.given += len(links)
        result.wrong += len(wrong)
        result.labelled += len(label.endpoints)
        result.found += len(hit)
        if item is not None and key_of(CALL, label.says) == key_of(CALL, item.says):
            result.addressed += len(label.endpoints)
            result.found_addressed += len(hit)
        if item is not None and item.status == AMBIGUOUS:
            result.ambiguous += 1
            result.among += any(_holds(c, p) for c in item.candidates for p in label.endpoints)
        result.said["endpoint" if label.endpoints else label.why or "", _said(item)] += 1
        if wrong:
            result.errors.append(("wrong link", label, item))
        elif len(hit) < len(label.endpoints):
            result.errors.append(("not found", label, item))
    for item in left:
        if item.status == MATCHED:
            result.given += len(item.links)
            result.wrong += len(item.links)
            result.errors.append(("link of a call that is not labelled", None, item))
    return result


# --- the command ----------------------------------------------------------------------------------


def draw_all() -> int:
    if SAMPLE.exists():
        print(f"{SAMPLE.as_posix()} is there already: it is drawn once", file=sys.stderr)
        return 1
    drawn = {repo: sample_of(repo) for one in SETS.values() for repo in one.get(SQL, ())}
    text = json.dumps(drawn, ensure_ascii=False, indent=1) + "\n"
    SAMPLE.write_text(text, encoding="utf-8", newline="\n")
    for repo, strata in drawn.items():
        told = ", ".join(f"{n} {len(s['drawn'])} of {s['files']}" for n, s in strata.items())
        print(f"{repo}: {told}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.links")
    parser.add_argument("what", choices=("sample",))
    parser.parse_args(argv)
    return draw_all()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
