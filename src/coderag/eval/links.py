"""Labelled calls of an API with the endpoints that answer them, whole paths of FastAPI and tables
in SQL, and how well the extractors and the linker find them (S30).

What is labelled, by whom, in which files, and how a record is compared with a label is in
eval/README.md, committed before anything was labelled.

    python -m coderag.eval.links sample            # draw the files for SQL
    python -m coderag.eval.links development       # may be run as often as it helps
    python -m coderag.eval.links golden --write    # links of the golden repositories
    python -m coderag.eval.links test              # once: it writes its report itself
"""

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from coderag.adapters.records import (
    ApiCall,
    DataAccess,
    Endpoint,
    Fact,
    final_calls,
    final_endpoints,
)
from coderag.adapters.registry import link_all
from coderag.config import Settings
from coderag.coverage import Tier, cover
from coderag.eval import aspnet
from coderag.eval.aspnet import (
    CLONES,
    Score,
    added,
    check_revision,
    draw,
    drawn_files,
    error_rows,
    error_table,
    normal_path,
    pair,
    rate,
    score_record,
    score_table,
    weighted,
)
from coderag.eval.markdown import table
from coderag.graph.api_links import CallReport, linked_calls, report_calls
from coderag.graph.build import SourceFile, graph_in_memory, read_repository
from coderag.linking import CallLink, link_calls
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


def added_links(scores: Iterable[LinkScore]) -> LinkScore:
    total = LinkScore()
    for one in scores:
        for entry in fields(LinkScore):
            mine, other = getattr(total, entry.name), getattr(one, entry.name)
            if entry.name == "said":
                mine.update(other)
            else:
                setattr(total, entry.name, mine + other)
    return total


# --- the records ----------------------------------------------------------------------------------


def read_clone(repo: str) -> list[SourceFile]:
    """The files of a clone, read as `rag index` reads them in the scope `all`."""
    check_revision(repo, REVISIONS)
    settings = Settings()
    sizes = settings.max_file_size_bytes, settings.max_chunk_bytes
    return read_repository(CLONES / repo, *sizes, "all")


def _lines(fact: Fact) -> Lines:
    place = fact.location
    return place.path, place.start_line, place.end_line


def _found_call(call: ApiCall, link: CallLink, served: Mapping[str, Lines]) -> Found:
    ends = tuple(served[endpoint] for endpoint in link.endpoints)
    return Found(
        CALL,
        *_lines(call),
        "call",
        (call.method, call.path.template if call.path is not None else None, call.host),
        tuple((one.method, one.path.template, one.host) for one in call.candidates),
        call.open,
        link.status.value,
        ends if link.status.value == MATCHED else (),
        ends if link.status.value == AMBIGUOUS else (),
        link.reason.value if link.reason is not None else None,
    )


def _found_endpoint(endpoint: Endpoint) -> Found:
    """A route whose beginning is not known does not say its whole path: it is left open."""
    says = (endpoint.method, endpoint.path.template, endpoint.handler.name)
    others = tuple((says[0], path.template, says[2]) for path in endpoint.candidates)
    kind = "endpoint" if endpoint.prefix_complete else "unserved"
    why = endpoint.open or (None if endpoint.prefix_complete else "prefix")
    return Found(ENDPOINT, *_lines(endpoint), kind, says, others, why)


def found_in(facts: Sequence[Fact], tests: Iterable[str]) -> list[Found]:
    """The records of a repository as they are compared with labels, without those of its tests."""
    tests = set(tests)
    endpoints = final_endpoints(facts)
    served = {endpoint.id: _lines(endpoint) for endpoint in endpoints}
    links = {link.call: link for link in link_calls(facts, tests.__contains__)}
    found = [_found_call(call, links[call.id], served) for call in final_calls(facts)]
    found += [_found_endpoint(endpoint) for endpoint in endpoints]
    found += [
        Found(
            SQL, *_lines(fact), "sql", (fact.operation.value, fact.collection, None), (), fact.open
        )
        for fact in facts
        if isinstance(fact, DataAccess) and fact.framework == "sql"
    ]
    return [one for one in found if one.file not in tests]


# --- measuring ------------------------------------------------------------------------------------


@dataclass(slots=True)
class Measured:
    """What a set gives, by repository."""

    scores: dict[str, dict[str, Score]] = field(default_factory=dict)  # by concept
    links: dict[str, LinkScore] = field(default_factory=dict)
    calls: dict[str, CallReport] = field(default_factory=dict)  # of the coverage report


def compare(
    name: str, repo: str, labels: Sequence[Label], found: Sequence[Found], drawn: Iterable[str]
) -> tuple[dict[str, Score], LinkScore | None]:
    """The scores of one repository; `drawn` are the files in which SQL is compared."""
    files = set(drawn)
    scores: dict[str, Score] = {}
    links = None
    for concept, repos in SETS[name].items():
        if repo not in repos:
            continue
        own = [label for label in labels if label.concept == concept and label.repo == repo]
        records = [
            one for one in found if one.concept == concept and (concept != SQL or one.file in files)
        ]
        if concept == CALL:
            links = score_links(own, records)
        if name != GOLDEN:  # there the calls are those the extractor gave
            scores[concept] = score(own, records)
    return scores, links


def measure(name: str) -> Measured:
    """Read the repositories of a set and compare what is found in them with the labels."""
    labels = [label for concept in SETS[name] for label in load_labels(file_of(name, concept))]
    sample = load_sample()
    made = Measured()
    repos = dict.fromkeys(repo for repos in SETS[name].values() for repo in repos)
    if name == GOLDEN:
        repos["bucketwise"] = None  # no endpoints, so no labels: only how its calls are taken
    for repo in repos:
        files = read_clone(repo)
        facts = link_all([file.reading for file in files]).facts
        found = found_in(facts, (file.path for file in files if file.is_test))
        drawn = drawn_files(sample, repo) if repo in sample else ()
        scores, links = compare(name, repo, labels, found, drawn)
        for concept, one in scores.items():
            made.scores.setdefault(concept, {})[repo] = one
        if links is not None:
            made.links[repo] = links
        if name != DEVELOPMENT:
            with closing(graph_in_memory(files)) as graph:
                made.calls[repo] = report_calls(linked_calls(graph) or ())
    return made


# --- the report -----------------------------------------------------------------------------------

REPORTS = Path("reports/eval/links")
TITLES = {
    CALL: "Calls to an API",
    ENDPOINT: "Endpoints of FastAPI with their whole path",
    SQL: "SQL",
}
GOALS = {CALL: (95, 80), ENDPOINT: (95, 90), SQL: (90, 80)}
WRONG_LINKS, FOUND_LINKS = 2, 90
_ABOUT = {
    DEVELOPMENT: "The extractors were written with these labels in sight: the numbers say that "
    "nothing is broken, not how good they are.",
    TEST: "Repositories that the session which wrote the extractors had not seen. Measured once.",
    GOLDEN: "The repositories of the golden set. The linker was written with them in sight; the "
    "labels name the endpoint of every call the extractor gave, and come from sessions that did "
    "not see the linker.",
}


def _percent(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.1f}%"


def _link_table(links: Mapping[str, LinkScore]) -> str:
    rows = [
        [
            repo,
            rate(one.wrong, one.given),
            rate(one.found, one.labelled),
            rate(one.found_addressed, one.addressed),
            str(one.ambiguous),
            str(one.among),
        ]
        for repo, one in [*links.items(), ("**All**", added_links(links.values()))]
    ]
    heads = ["Repository", "Wrong", "Found", "Found where the call is right"]
    return table([*heads, "Ambiguous calls", "with the right one among them"], rows)


def _reason_table(links: Mapping[str, LinkScore]) -> str:
    said = added_links(links.values()).said
    rows = [[label, record, str(count)] for (label, record), count in sorted(said.items())]
    return table(["The label says", "The linker says", "Calls"], rows, left=(0, 1))


def _place(lines: Lines) -> str:
    return f"{lines[0]}:{lines[1]}"


def _link_errors(links: Mapping[str, LinkScore]) -> str:
    rows = []
    for repo, one in links.items():
        for kind, label, item in one.errors:
            where = (
                f"{label.file}:{label.line}"
                if label
                else _place((item.file, item.start, 0))
                if item
                else ""
            )
            wanted = ", ".join(f"{file}:{line}" for file, line in label.endpoints) if label else "–"
            given = item.links or item.candidates if item is not None else ()
            told = f"{_said(item)}" + (f" ({', '.join(map(_place, given))})" if given else "")
            rows.append([repo, f"`{where}`", kind, wanted or f"{label.why if label else ''}", told])
    return table(["Repository", "Call", "Error", "Label", "Linker"], rows, left=(0, 1, 2, 3, 4))


def _call_table(calls: Mapping[str, CallReport]) -> str:
    reasons = sorted({reason for one in calls.values() for reason in one.reasons})
    rows = [
        [
            repo,
            str(one.calls),
            rate(one.matched, one.calls),
            str(one.ambiguous),
            *(str(one.reasons.get(reason, 0)) for reason in reasons),
            str(one.wrappers),
        ]
        for repo, one in calls.items()
    ]
    return table(
        ["Repository", "Calls", "Matched", "Ambiguous", *(f"`{r}`" for r in reasons), "Wrappers"],
        rows,
    )


def render(name: str, made: Measured, sample: Mapping[str, Any], revision: str) -> str:
    parts = [
        f"# Calls, endpoints, SQL and links: the {name} set",
        "Made by `python -m coderag.eval.links`; what is labelled and how it is compared is in "
        f"[eval/README.md](../../../eval/README.md). {_ABOUT[name]}",
        f"Extractors and linker as of `{revision}`.",
    ]
    for concept, by_repo in made.scores.items():
        total = added(by_repo.values())
        precision, recall = GOALS[concept]
        reached = f"{_percent(total.precision)} and {_percent(total.recall)}"
        parts += [
            f"## {TITLES[concept]}",
            f"Goal: precision {precision}%, recall {recall}%. Reached: {reached}.",
            score_table(SAYS[concept], by_repo),
        ]
        if concept == SQL and (both := weighted(by_repo, sample)) is not None:
            told = f"precision {_percent(both[0])}, recall {_percent(both[1])}"
            parts.append(f"Weighted by the size of the strata: {told}.")
        if total.unanswered:
            told = ", ".join(f"{what} {n}" for what, n in sorted(total.unanswered.items()))
            parts.append(f"Labels without an answer, and what was given for them: {told}.")
        if total.reasons:
            told = ", ".join(f"`{why}` {n}" for why, n in total.reasons.most_common())
            parts.append(f"Reasons of open records: {told}.")
        if total.errors:
            kinds = Counter(kind for kind, _, _ in total.errors)
            told = ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items()))
            parts += [f"Errors: {told}.", error_table(by_repo)]
    if made.links:
        every = added_links(made.links.values())
        reached = f"{_percent(every.wrong_rate)} wrong, {_percent(every.recall)} found"
        parts += [
            "## Links from a call to its endpoint",
            f"Goal: at most {WRONG_LINKS}% wrong, at least {FOUND_LINKS}% found. "
            f"Reached: {reached}.",
            _link_table(made.links),
            _reason_table(made.links),
        ]
        if every.errors:
            parts.append(_link_errors(made.links))
    if made.calls:
        parts += [
            "## What the coverage report says",
            "Without the calls of tests. A wrapper is a call whose path is a parameter of the "
            "function around it: what calls the function is counted.",
            _call_table(made.calls),
        ]
    return "\n\n".join(parts) + "\n"


def record(made: Measured, revision: str) -> dict[str, Any]:
    """The numbers and the errors as JSON keeps them."""
    return {
        "revision": revision,
        "scores": {
            concept: {repo: score_record(one) for repo, one in by_repo.items()}
            for concept, by_repo in made.scores.items()
        },
        "links": {
            repo: {
                **{
                    entry.name: getattr(one, entry.name)
                    for entry in fields(LinkScore)
                    if isinstance(getattr(one, entry.name), int)
                },
                "said": {" -> ".join(pair): count for pair, count in sorted(one.said.items())},
                "errors": error_rows(one.errors),
            }
            for repo, one in made.links.items()
        },
        "calls": {
            repo: {entry.name: getattr(one, entry.name) for entry in fields(CallReport)}
            for repo, one in made.calls.items()
        },
    }


# --- the command ----------------------------------------------------------------------------------


def _git(*words: str) -> str:
    done = subprocess.run(["git", *words], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def run(name: str, write: bool) -> int:
    report, numbers = REPORTS / f"{name}.md", REPORTS / f"{name}.json"
    is_changed = bool(_git("status", "--porcelain", "--", "src", "eval/links"))
    if name == TEST:
        if report.exists() or numbers.exists():
            print(
                f"{report.as_posix()} is there already: the test set is measured once",
                file=sys.stderr,
            )
            return 1
        if is_changed:
            print("commit the extractors first: the report names their commit", file=sys.stderr)
            return 1
    revision = _git("rev-parse", "--short", "HEAD") + (" with changes" if is_changed else "")
    made = measure(name)
    text = render(name, made, load_sample(), revision)
    if name == TEST or write:
        REPORTS.mkdir(parents=True, exist_ok=True)
        kept = json.dumps(record(made, revision), ensure_ascii=False, indent=1) + "\n"
        numbers.write_text(kept, encoding="utf-8", newline="\n")
        report.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {report.as_posix()} and {numbers.as_posix()}")
    else:
        print(text)
    return 0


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
    parser.add_argument("what", choices=("sample", *SETS))
    parser.add_argument("--write", action="store_true", help="write the report and its numbers")
    args = parser.parse_args(argv)
    return draw_all() if args.what == "sample" else run(args.what, args.write)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
