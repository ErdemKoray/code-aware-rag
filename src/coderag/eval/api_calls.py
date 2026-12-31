"""Labelled API calls, and how well the extractors find them (S28).

A label says which request a line of a repository asks for. What is labelled, by whom, and how an
extracted call is compared with it is in eval/README.md, committed before a call was labelled.

    python -m coderag.eval.api_calls development            # may be run as often as it helps
    python -m coderag.eval.api_calls test -o report.md      # once
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from coderag.adapters.records import final_calls
from coderag.adapters.registry import link_all
from coderag.config import Settings
from coderag.eval.markdown import table
from coderag.graph.build import read_repository

FOLDER = Path("eval/api_calls")
SETS = {"development": FOLDER / "development.jsonl", "test": FOLDER / "test.jsonl"}
CLONES = Path("data/repos")
REVISIONS = {
    "tempo": "df63bad9902d697fdae1e257a8ca97d8f45232e3",
    "openstudy": "e1d73643ef723b9bccfc0b2d3e3707b5cabf49ba",
    "bucketwise": "27ff33ad401dd8d2c565cf4f6009f418e512cb76",
    "booklogr": "af82e44c220f02ba6d7bfb89b8c4b040ea554550",
    "easy-quick-form": "3950a7a0beb99758e3de69a509d48c7875c0224e",
    "hirenest": "488a245a955b8bb660c7500cf06a4fda746516b4",
}
CALL, WRAPPER = "call", "wrapper"
MIN_QUOTE = 6
_FIELDS = {"file", "line", "quote", "kind", "method", "path", "host"}


@dataclass(frozen=True, slots=True, kw_only=True)
class Label:
    file: str
    line: int
    quote: str
    kind: str  # "call" or "wrapper"
    method: str | None
    path: str | None
    host: str | None = None
    repo: str = ""

    @property
    def says(self) -> tuple[str, str | None, str | None, str | None]:
        return self.kind, self.method, self.path, self.host


def parse_label(data: object, where: str, repo: str = "") -> Label:
    """A label from its JSON object. Raises ValueError when it is not well formed."""
    if not isinstance(data, dict) or set(data) - {"repo"} != _FIELDS:
        raise ValueError(f"{where}: must have exactly {sorted(_FIELDS)}")
    if data["kind"] not in (CALL, WRAPPER) or type(data["line"]) is not int:
        raise ValueError(f"{where}: kind is call or wrapper, line a whole number")
    if not all(isinstance(data[name], str) for name in ("file", "quote")):
        raise ValueError(f"{where}: file and quote are strings")
    label = Label(**{"repo": repo, **data})
    if label.method is not None and label.method != label.method.upper():
        raise ValueError(f"{where}: the method is upper case")
    if label.path is not None:
        if label.kind == WRAPPER:
            raise ValueError(f"{where}: a wrapper has no path")
        if not label.path.startswith("/") or "?" in label.path or "$" in label.path:
            raise ValueError(f"{where}: not a path of a URL: {label.path!r}")
    return label


def load_labels(path: Path) -> list[Label]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [parse_label(json.loads(x), f"{path.name} line {n}") for n, x in enumerate(lines, 1)]


def save_labels(labels: Iterable[Label], path: Path) -> None:
    names = ("repo", "file", "line", "quote", "kind", "method", "path", "host")
    rows = ({name: getattr(label, name) for name in names} for label in labels)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def misplaced(label: Label, clone: Path) -> str | None:
    """What is wrong with the place a label names; None when the quote is on its line."""
    file = clone / label.file
    if not file.is_file():
        return "no such file"
    lines = file.read_text(encoding="utf-8", errors="replace").split("\n")
    if not 1 <= label.line <= len(lines):
        return "no such line"
    if len(label.quote) < MIN_QUOTE or label.quote not in lines[label.line - 1]:
        return "the quote is not on the line"
    return None


# --- scoring --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Found:
    """An extracted call, as it is compared with a label."""

    file: str
    start: int
    end: int
    method: str | None
    path: str | None
    client: str


@dataclass(slots=True)
class Score:
    right: int = 0
    named: int = 0  # extracted calls that name a path
    wanted: int = 0  # labels that name a path
    method_right: int = 0  # of the labels with a path whose call was found with one
    path_right: int = 0
    both_named: int = 0
    left_open: int = 0
    dropped: int = 0
    pathless: Counter[str] = field(default_factory=Counter)  # labels without a path -> what came
    errors: list[tuple[str, Label | None, Found | None]] = field(default_factory=list)

    @property
    def precision(self) -> float | None:
        return self.right / self.named if self.named else None

    @property
    def recall(self) -> float | None:
        return self.right / self.wanted if self.wanted else None


def normal(path: str | None) -> str | None:
    """A path without a query and without "/" at its end; variables that touch are one."""
    if path is None:
        return None
    return "/" + re.sub(r"(?:\{\})+", "{}", path.partition("?")[0]).strip("/")


def score(labels: Sequence[Label], found: Sequence[Found]) -> Score:
    """Compare the calls of one repository. Each label and each call is used once; among several
    on the same lines those that say the same go together first."""
    result = Score()
    free: dict[str, list[Found]] = defaultdict(list)
    for call in sorted(found, key=lambda call: (call.file, call.start, call.end)):
        free[call.file].append(call)
        result.named += call.path is not None
    pairs: dict[int, Found | None] = {}

    def right(label: Label, call: Found) -> bool:
        return (label.method, normal(label.path)) == (call.method, normal(call.path))

    for exact in (True, False):
        for index, label in enumerate(labels):
            if index in pairs:
                continue
            here = [call for call in free[label.file] if call.start <= label.line <= call.end]
            if exact:
                here = [call for call in here if right(label, call)]
            if here:  # the innermost: a call can stand among the arguments of another
                chosen = min(here, key=lambda call: (call.end - call.start, -call.start))
                free[label.file].remove(chosen)
                pairs[index] = chosen
    for index, label in enumerate(labels):
        call = pairs.get(index)
        if label.path is None:
            state = "nothing" if call is None else "without a path"
            if call is not None and call.path is not None:
                state = "with a path"
                result.errors.append(("path where there is none", label, call))
            result.pathless[f"{label.kind}: {state}"] += 1
            continue
        result.wanted += 1
        if call is None:
            result.dropped += 1
            result.errors.append(("dropped", label, None))
        elif call.path is None:
            result.left_open += 1
            result.errors.append(("left open", label, call))
        else:
            same_path = normal(call.path) == normal(label.path)
            same_method = call.method == label.method
            result.both_named += 1
            result.path_right += same_path
            result.method_right += same_method
            result.right += same_path and same_method
            if not (same_path and same_method):
                kind = "wrong method" if same_path else "wrong path"
                result.errors.append((kind, label, call))
    for calls in free.values():
        for call in calls:
            if call.path is not None:
                result.errors.append(("not labelled", None, call))
    return result


def extracted(repo: str) -> list[Found]:
    """The API calls the adapters find in the code of a clone, tests left out."""
    settings = Settings()
    files = read_repository(
        CLONES / repo, settings.max_file_size_bytes, settings.max_chunk_bytes, "all"
    )
    tests = {file.path for file in files if file.is_test}
    return [
        Found(
            fact.location.path,
            fact.location.start_line,
            fact.location.end_line,
            fact.method,
            fact.path.template if fact.path is not None else None,
            fact.client,
        )
        for fact in final_calls(link_all([file.reading for file in files]).facts)
        if fact.location.path not in tests
        and fact.location.path.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts"))
    ]


# --- the report -----------------------------------------------------------------------------------


def _rate(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "–"


def added(scores: Iterable[Score]) -> Score:
    total = Score()
    for one in scores:
        for (
            name
        ) in "right named wanted method_right path_right both_named left_open dropped".split():
            setattr(total, name, getattr(total, name) + getattr(one, name))
        total.pathless.update(one.pathless)
        total.errors += one.errors
    return total


def render(name: str, scores: Mapping[str, Score]) -> str:
    rows = []
    for repo, one in [*scores.items(), ("**All**", added(scores.values()))]:
        rows.append(
            [
                repo,
                _rate(one.right, one.named),
                _rate(one.right, one.wanted),
                _rate(one.path_right, one.both_named),
                _rate(one.method_right, one.both_named),
                str(one.left_open),
                str(one.dropped),
            ]
        )
    headers = ["Repository", "Precision", "Recall", "Path right", "Method right"]
    parts = [f"## The {name} set", table([*headers, "Left open", "Dropped"], rows)]
    total = added(scores.values())
    without = ", ".join(f"{what} {count}" for what, count in sorted(total.pathless.items()))
    parts.append(f"Labels without a path, and what was given for them: {without or 'none'}.")
    kinds = Counter(kind for kind, _, _ in total.errors)
    parts.append("Errors: " + (", ".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "none"))
    lines = []
    for repo, one in scores.items():
        for kind, label, call in one.errors:
            file = label.file if label else call.file if call else ""
            line = label.line if label else call.start if call else 0
            said = f"{label.method} {label.path}" if label else "–"
            given = f"{call.method} {call.path}" if call else "–"
            lines.append([repo, f"`{file}:{line}`", kind, f"`{said}`", f"`{given}`"])
    if lines:
        parts.append(table(["Repository", "Place", "Error", "Label", "Extracted"], lines))
    return "\n\n".join(parts) + "\n"


def _record(score: Score) -> dict[str, object]:
    """A score as JSON keeps it."""
    numbers = {name: getattr(score, name) for name in Score.__slots__}
    errors = [
        {
            "kind": kind,
            "label": asdict(label) if label is not None else None,
            "extracted": asdict(call) if call is not None else None,
        }
        for kind, label, call in score.errors
    ]
    return {**numbers, "pathless": dict(sorted(score.pathless.items())), "errors": errors}


def measure(name: str) -> dict[str, Score]:
    by_repo: dict[str, list[Label]] = defaultdict(list)
    for label in load_labels(SETS[name]):
        by_repo[label.repo].append(label)
    return {repo: score(labels, extracted(repo)) for repo, labels in by_repo.items()}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.api_calls")
    parser.add_argument("set", choices=sorted(SETS))
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--json", type=Path, help="the numbers and the errors, as a record")
    given = parser.parse_args(argv)
    scores = measure(given.set)
    text = render(given.set, scores)
    if given.json is not None:
        given.json.parent.mkdir(parents=True, exist_ok=True)
        data = {repo: _record(one) for repo, one in scores.items()}
        given.json.write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
    if given.output is None:
        print(text)
    else:
        given.output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
