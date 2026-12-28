"""A saved evaluation run (S11): what was asked, with which code and settings, and what came back.

A run is one JSON file in `reports/eval/` and a markdown report beside it. It keeps, for every
question, the ranked hits of the search, so the measures can be computed again from the file and
two runs can be compared question by question (`eval.diff`). The file also says which commit of
this project made it (and whether the working tree had changes), which repository revision and
golden set it was asked about, and the settings of the index and the channel.
"""

import hashlib
import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coderag.eval.answer_report import render_answers
from coderag.eval.answers import AnswerSection, section_from_data, section_to_data
from coderag.eval.golden import GoldenQuestion
from coderag.eval.markdown import table
from coderag.eval.metrics import (
    CUTOFFS,
    DEPTH,
    SOURCES,
    Metrics,
    Outcome,
    breakdown,
    measure,
    outcome_of,
)
from coderag.eval.retrieval import QuestionResult
from coderag.index.store import Hit

SCHEMA = 1
TYPE_ORDER = ("definition", "how_it_works", "flow", "dependencies", "multi_file")


class RunError(Exception):
    """A run file that cannot be read, or a run that cannot be found."""


@dataclass(frozen=True, slots=True)
class HitRecord:
    path: str
    start_line: int
    end_line: int
    qualified_name: str | None
    kind: str
    score: float


@dataclass(frozen=True, slots=True)
class QuestionRecord:
    id: str
    type: str
    source: str
    question: str
    expected_files: tuple[str, ...]
    file_ranks: tuple[int | None, ...]
    place_rank: int | None
    hits: tuple[HitRecord, ...]

    @property
    def outcome(self) -> Outcome:
        return Outcome(self.id, self.type, self.source, self.file_ranks, self.place_rank)


@dataclass(frozen=True, slots=True)
class EvalRun:
    run_id: str
    created_at: str  # UTC, ISO 8601
    mode: str  # "dense", "sparse", ...
    commit: str  # of this project; "unknown" outside git
    dirty: bool  # the working tree differed from the commit
    repository: str  # what the index was made from (`repository_revision`)
    golden_sha256: str
    golden_questions: int
    depth: int
    settings: Mapping[str, str | int | float]
    query_cache: Mapping[str, int] | None  # dense only: queries, cached, sent, tokens
    questions: tuple[QuestionRecord, ...]
    answers: AnswerSection | None = None  # `rag eval --answers`: the answers and their scores

    @property
    def outcomes(self) -> list[Outcome]:
        return [q.outcome for q in self.questions]

    @property
    def metrics(self) -> Metrics:
        return measure(self.outcomes)


# --- making a run -------------------------------------------------------------------------------


def record_of(result: QuestionResult) -> QuestionRecord:
    question = result.question
    outcome = outcome_of(question, result.file_ranks, result.place_rank)
    return QuestionRecord(
        id=question.id,
        type=outcome.type,
        source=outcome.source,
        question=question.question,
        expected_files=question.expected_files,
        file_ranks=outcome.file_ranks,
        place_rank=outcome.place_rank,
        hits=tuple(_hit_record(hit) for hit in result.hits),
    )


def _hit_record(hit: Hit) -> HitRecord:
    return HitRecord(
        path=hit.path,
        start_line=hit.start_line,
        end_line=hit.end_line,
        qualified_name=hit.qualified_name,
        kind=hit.kind,
        score=hit.score,
    )


def golden_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state(root: Path) -> tuple[str, bool]:
    """The commit of the project at `root` and whether the tree has changes (the saved runs
    themselves do not count). ("unknown", False) when git cannot say."""

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", "-C", str(root), *args],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip()

    commit = git("rev-parse", "HEAD")
    if not commit:
        return "unknown", False
    changes = git("status", "--porcelain", "--", ".", ":(exclude)reports/eval")
    return commit, bool(changes)


def new_run(
    results: Sequence[QuestionResult],
    *,
    mode: str,
    repository: str,
    golden: Path,
    settings: Mapping[str, str | int | float],
    query_cache: Mapping[str, int] | None,
    project_root: Path,
    depth: int = DEPTH,
    now: datetime | None = None,
) -> EvalRun:
    moment = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    commit, dirty = git_state(project_root)
    short = commit[:7] if commit != "unknown" else "nogit"
    return EvalRun(
        run_id=f"{moment:%Y%m%d-%H%M%S}-{mode}-{short}",
        created_at=moment.isoformat(),
        mode=mode,
        commit=commit,
        dirty=dirty,
        repository=repository,
        golden_sha256=golden_digest(golden),
        golden_questions=len(results),
        depth=depth,
        settings=dict(settings),
        query_cache=dict(query_cache) if query_cache is not None else None,
        questions=tuple(record_of(r) for r in results),
    )


# --- the file ------------------------------------------------------------------------------------


def to_json(run: EvalRun) -> str:
    data = {
        "schema": SCHEMA,
        "run_id": run.run_id,
        "created_at": run.created_at,
        "mode": run.mode,
        "code": {"commit": run.commit, "dirty": run.dirty},
        "repository": run.repository,
        "golden": {"sha256": run.golden_sha256, "questions": run.golden_questions},
        "depth": run.depth,
        "settings": dict(run.settings),
        "query_cache": dict(run.query_cache) if run.query_cache is not None else None,
        "questions": [
            {
                "id": q.id,
                "type": q.type,
                "source": q.source,
                "question": q.question,
                "expected_files": list(q.expected_files),
                "file_ranks": list(q.file_ranks),
                "place_rank": q.place_rank,
                "hits": [
                    {
                        "path": h.path,
                        "start_line": h.start_line,
                        "end_line": h.end_line,
                        "qualified_name": h.qualified_name,
                        "kind": h.kind,
                        "score": h.score,
                    }
                    for h in q.hits
                ],
            }
            for q in run.questions
        ],
    }
    if run.answers is not None:
        data["answers"] = section_to_data(run.answers)
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def from_json(text: str, where: str = "run") -> EvalRun:
    try:
        data = json.loads(text)
        if data["schema"] != SCHEMA:
            raise RunError(f"{where}: schema {data['schema']!r}, this program reads {SCHEMA}")
        questions = tuple(
            QuestionRecord(
                id=q["id"],
                type=q["type"],
                source=q["source"],
                question=q["question"],
                expected_files=tuple(q["expected_files"]),
                file_ranks=tuple(q["file_ranks"]),
                place_rank=q["place_rank"],
                hits=tuple(HitRecord(**h) for h in q["hits"]),
            )
            for q in data["questions"]
        )
        return EvalRun(
            run_id=data["run_id"],
            created_at=data["created_at"],
            mode=data["mode"],
            commit=data["code"]["commit"],
            dirty=bool(data["code"]["dirty"]),
            repository=data["repository"],
            golden_sha256=data["golden"]["sha256"],
            golden_questions=data["golden"]["questions"],
            depth=data["depth"],
            settings=data["settings"],
            query_cache=data["query_cache"],
            questions=questions,
            answers=section_from_data(data["answers"]) if "answers" in data else None,
        )
    except (KeyError, TypeError, ValueError) as error:
        if isinstance(error, RunError):
            raise
        raise RunError(f"{where}: not a saved evaluation run ({error})") from error


def with_free_id(run: EvalRun, directory: Path) -> EvalRun:
    """The run under an id no saved run in `directory` has (`-2`, `-3` ... after a repeat within
    the same second), so a run never overwrites another."""
    run_id, number = run.run_id, 1
    while (directory / f"{run_id}.json").exists():
        number += 1
        run_id = f"{run.run_id}-{number}"
    return replace(run, run_id=run_id)


def save_run(run: EvalRun, directory: Path) -> tuple[Path, Path]:
    """Write the JSON and the markdown report of a run; returns their paths."""
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / f"{run.run_id}.json"
    report_path = directory / f"{run.run_id}.md"
    json_path.write_text(to_json(run), encoding="utf-8", newline="\n")
    report_path.write_text(render_run(run), encoding="utf-8", newline="\n")
    return json_path, report_path


def load_run(path: Path) -> EvalRun:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise RunError(f"{path.as_posix()}: cannot be read ({error.strerror})") from error
    return from_json(text, path.name)


def find_run(reference: str, directory: Path) -> Path:
    """A run file from a path, a file name in `directory`, or the start of a run id."""
    given = Path(reference)
    if given.is_file():
        return given
    for candidate in (directory / reference, directory / f"{reference}.json"):
        if candidate.is_file():
            return candidate
    matches = sorted(directory.glob(f"{reference}*.json")) if directory.is_dir() else []
    if len(matches) == 1:
        return matches[0]
    if matches:
        names = ", ".join(m.stem for m in matches[:5])
        raise RunError(f"{reference!r} matches several runs: {names}")
    raise RunError(f"no run {reference!r} (looked in {directory.as_posix()})")


# --- the report ----------------------------------------------------------------------------------


def _count(count: int, total: int) -> str:
    return f"{count}/{total} ({count / total:.0%})" if total else "n/a"


def _rank(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def measure_rows(metrics: Metrics) -> list[tuple[str, str]]:
    """The measures of a run as (label, value), in the order the reports show them."""
    total = metrics.questions
    rows = [(f"Hit@{k}", _count(metrics.hit_count(k), total)) for k in CUTOFFS]
    rows += [(f"Recall@{k}", f"{metrics.recall(k):.3f}") for k in CUTOFFS]
    rows.append(("MRR", f"{metrics.mrr:.3f}"))
    rows.append((f"Place hit@{DEPTH}", _count(metrics.places, total)))
    return rows


def _group_table(title: str, groups: Sequence[tuple[Any, Metrics]]) -> list[str]:
    headers = [title, "Questions"]
    headers += [f"Hit@{k}" for k in CUTOFFS] + [f"Recall@{k}" for k in CUTOFFS] + ["MRR"]
    rows = []
    for name, m in groups:
        row = [str(name), str(m.questions)]
        row += [_count(m.hit_count(k), m.questions) for k in CUTOFFS]
        row += [f"{m.recall(k):.3f}" for k in CUTOFFS] + [f"{m.mrr:.3f}"]
        rows.append(row)
    return [table(headers, rows, left=(0,))]


def render_run(run: EvalRun) -> str:
    outcomes = run.outcomes
    metrics = run.metrics
    state = f"`{run.commit[:12]}`" + (" (working tree had changes)" if run.dirty else "")
    lines = [
        f"# Retrieval evaluation: {run.mode}",
        "",
        f"The {run.golden_questions} golden questions asked of the {run.mode} search of the "
        f"index, {run.depth} results each, without query rewriting. A question "
        "is *hit* at k when a chunk of an expected file is among the top k.",
        "",
        f"- Run: `{run.run_id}` ({run.created_at})",
        f"- Code: {state}",
        f"- Repository: `{run.repository}`",
        f"- Golden set: {run.golden_questions} questions, sha256 `{run.golden_sha256[:16]}`",
    ]
    for key in sorted(run.settings):
        lines.append(f"- {key}: `{run.settings[key]}`")
    if run.query_cache is not None:
        cache = run.query_cache
        lines.append(
            f"- Query vectors: {cache['queries']} (from the cache: {cache['cached']}, sent to the "
            f"service: {cache['sent']}, tokens: {cache['tokens']})"
        )
    lines += ["", "## Summary", "", "| Measure | Result |", "|---|---|"]
    lines += [f"| {label} | {value} |" for label, value in measure_rows(metrics)]
    lines += [
        "",
        "Hit@k: share of questions with a chunk of an expected file in the top k. Recall@k: mean "
        "share of the expected files that have a chunk in the top k. MRR: mean of 1 / rank of "
        "the first chunk of an expected file (0 if none in the top "
        f"{run.depth}). Place hit: a chunk that overlaps an expected line range, or is an "
        "expected symbol.",
        "",
        "### By question type",
        "",
    ]
    lines += _group_table("Type", breakdown(outcomes, lambda o: o.type, TYPE_ORDER))
    lines += ["", "### By where the answer is", ""]
    lines += _group_table("Answer in", breakdown(outcomes, lambda o: o.source, SOURCES))
    lines += [
        "",
        "## Questions",
        "",
        "`File rank` is the rank of the first chunk of an expected file, `Files` the expected "
        f"files with a chunk in the top {run.depth}, `Place rank` the rank of the first chunk "
        "at an expected place.",
        "",
    ]
    rows = []
    for q in run.questions:
        found = sum(1 for rank in q.file_ranks if rank is not None)
        text = q.question if len(q.question) <= 80 else q.question[:77] + "..."
        rows.append(
            [
                q.id,
                q.type,
                q.source,
                _rank(q.outcome.file_rank),
                f"{found}/{len(q.file_ranks)}",
                _rank(q.place_rank),
                text,
            ]
        )
    lines.append(
        table(
            ["Id", "Type", "Answer in", "File rank", "Files", "Place rank", "Question"],
            rows,
            left=(0, 1, 2, 6),
        )
    )
    lines += ["", "## Hits per question"]
    for q in run.questions:
        rank = q.outcome.file_rank
        verdict = f"expected file at rank {rank}" if rank else f"NOT found in top {run.depth}"
        lines += ["", f"### {q.id}: {verdict}", "", q.question, ""]
        lines += ["Expected: " + ", ".join(f"`{f}`" for f in q.expected_files), "", "```"]
        wanted = set(q.expected_files)
        for position, hit in enumerate(q.hits, start=1):
            mark = "*" if hit.path in wanted else " "
            name = hit.qualified_name or "<module>"
            lines.append(
                f"{mark} {position:>2}  {hit.score:.4f}  {hit.path}:{hit.start_line}-{hit.end_line}"
                f"  {name}  [{hit.kind}]"
            )
        lines.append("```")
    lines += ["", "`*` marks a chunk of an expected file.", ""]
    if run.answers is not None:
        lines += render_answers(run.answers)
    return "\n".join(lines)


__all__ = [
    "EvalRun",
    "GoldenQuestion",
    "HitRecord",
    "QuestionRecord",
    "RunError",
    "find_run",
    "from_json",
    "git_state",
    "load_run",
    "new_run",
    "record_of",
    "render_run",
    "save_run",
    "to_json",
    "with_free_id",
]
