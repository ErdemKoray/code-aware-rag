"""The retrieval baselines: the golden questions asked of one channel of the index (S08, S09).

Each question is asked of the dense channel (embedded as a query, the nearest chunks are taken) or
of the sparse one (the words of the question against the words of the chunks); the expected file
is "found" when a chunk of it is among the top `k`. Nothing here tries to improve the result: it
is the number later sprints (fusion, rerank) have to beat.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from coderag.embed.base import Embedder
from coderag.eval.golden import GoldenQuestion
from coderag.index.store import ChunkStore, Hit

TOP_K = 10
CUTOFFS = (1, 3, 5, 10)


@dataclass(frozen=True, slots=True)
class QuestionResult:
    question: GoldenQuestion
    hits: tuple[Hit, ...]
    file_rank: int | None  # rank (1-based) of the first chunk of an expected file
    files_found: int  # how many of the expected files have a chunk in the top k
    place_rank: int | None  # rank of the first chunk that holds an expected symbol or line range
    file_ranks: tuple[int | None, ...] = ()  # per expected file: rank of its first chunk

    @property
    def found(self) -> bool:
        return self.file_rank is not None


def _holds_expected_place(hit: Hit, question: GoldenQuestion) -> bool:
    for lines in question.expected_lines:
        if hit.path == lines.file and hit.start_line <= lines.end and lines.start <= hit.end_line:
            return True
    if question.expected_lines or hit.qualified_name is None:
        return False
    return f"{hit.path}::{hit.qualified_name}" in question.expected_symbols


def judge(question: GoldenQuestion, hits: Sequence[Hit]) -> QuestionResult:
    """Where the expected files and places are among the ranked hits."""
    wanted = set(question.expected_files)
    file_rank = next((r for r, h in enumerate(hits, 1) if h.path in wanted), None)
    place_rank = next(
        (r for r, h in enumerate(hits, 1) if _holds_expected_place(h, question)), None
    )
    first: dict[str, int] = {}
    for rank, hit in enumerate(hits, 1):
        first.setdefault(hit.path, rank)
    return QuestionResult(
        question=question,
        hits=tuple(hits),
        file_rank=file_rank,
        files_found=len({h.path for h in hits} & wanted),
        place_rank=place_rank,
        file_ranks=tuple(first.get(file) for file in question.expected_files),
    )


def evaluate_dense(
    questions: Sequence[GoldenQuestion],
    embedder: Embedder,
    store: ChunkStore,
    k: int = TOP_K,
    on_question: Callable[[int, int], None] | None = None,
) -> list[QuestionResult]:
    """Ask every question of the dense index and judge the top `k`."""
    results = []
    for number, question in enumerate(questions, start=1):
        hits = store.search(embedder.embed_query(question.question), limit=k)
        results.append(judge(question, hits))
        if on_question is not None:
            on_question(number, len(questions))
    return results


def evaluate_sparse(
    questions: Sequence[GoldenQuestion],
    store: ChunkStore,
    k: int = TOP_K,
    on_question: Callable[[int, int], None] | None = None,
) -> list[QuestionResult]:
    """Ask every question of the sparse index and judge the top `k`; nothing is embedded."""
    results = []
    for number, question in enumerate(questions, start=1):
        results.append(judge(question, store.search_sparse(question.question, limit=k)))
        if on_question is not None:
            on_question(number, len(questions))
    return results


def _rate(count: int, total: int) -> str:
    return f"{count}/{total} ({count / total:.0%})" if total else "n/a"


def _rank(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def hits_section(results: Sequence[QuestionResult], k: int = TOP_K) -> list[str]:
    """The markdown lines that list the hits of every question."""
    lines = ["", "## Hits per question", ""]
    for r in results:
        verdict = f"expected file at rank {r.file_rank}" if r.found else f"NOT found in top {k}"
        lines += [
            f"### {r.question.id}: {verdict}",
            "",
            r.question.question,
            "",
            "Expected: " + ", ".join(f"`{f}`" for f in r.question.expected_files),
            "",
        ]
        wanted_files = set(r.question.expected_files)
        lines.append("```")
        for rank, hit in enumerate(r.hits, start=1):
            mark = "*" if hit.path in wanted_files else " "
            name = hit.qualified_name or "<module>"
            lines.append(
                f"{mark} {rank:>2}  {hit.score:.4f}  {hit.path}:{hit.start_line}-{hit.end_line}  "
                f"{name}  [{hit.kind}]"
            )
        lines += ["```", ""]
    lines.append("`*` marks a chunk of an expected file.")
    return lines


def render_dense_report(
    results: Sequence[QuestionResult], model: str, revision: str, points: int, k: int = TOP_K
) -> str:
    """A markdown report: the summary, a row per question, and the hits of every question."""
    total = len(results)
    lines = [
        "# Dense retrieval baseline",
        "",
        f"The {total} golden questions asked of the dense index alone: no sparse search, no "
        f"rerank, no query rewriting. A question is *found* when a chunk of an expected file is "
        f"among the top {k}.",
        "",
        f"- Repository: `{revision}`",
        f"- Embedding model: `{model}`; points in the index: {points}",
        "",
        "## Summary",
        "",
        "| Measure | Result |",
        "|---|---|",
    ]
    for cutoff in sorted({c for c in CUTOFFS if c <= k} | {k}):
        count = sum(1 for r in results if r.file_rank is not None and r.file_rank <= cutoff)
        lines.append(f"| Expected file in top {cutoff} | {_rate(count, total)} |")
    reciprocal = [1 / r.file_rank if r.file_rank else 0.0 for r in results]
    lines.append(
        f"| Mean reciprocal rank of the first expected file | {sum(reciprocal) / total:.3f} |"
    )
    places = sum(1 for r in results if r.place_rank is not None)
    lines.append(f"| Expected symbol or lines in top {k} | {_rate(places, total)} |")
    every = sum(1 for r in results if r.files_found == len(r.question.expected_files))
    lines.append(f"| Every expected file in top {k} | {_rate(every, total)} |")

    lines += [
        "",
        "### By question type",
        "",
        f"| Type | Questions | File in top {k} |",
        "|---|---:|---:|",
    ]
    types = Counter(r.question.type.value for r in results)
    for kind in sorted(types):
        found = sum(1 for r in results if r.question.type.value == kind and r.found)
        lines.append(f"| {kind} | {types[kind]} | {found} |")

    lines += [
        "",
        "## Questions",
        "",
        f"`File rank` is the rank of the first chunk of an expected file, `Files` the expected "
        f"files found in the top {k} out of those expected, `Place rank` the rank of the first "
        "chunk that overlaps an expected line range (or is an expected symbol).",
        "",
        "| Id | Type | File rank | Files | Place rank | Question |",
        "|---|---|---:|---:|---:|---|",
    ]
    for r in results:
        text = r.question.question
        text = text if len(text) <= 80 else text[:77] + "..."
        wanted = len(r.question.expected_files)
        lines.append(
            f"| {r.question.id} | {r.question.type.value} | {_rank(r.file_rank)} "
            f"| {r.files_found}/{wanted} | {_rank(r.place_rank)} | {text} |"
        )

    lines += hits_section(results, k)
    return "\n".join(lines) + "\n"
