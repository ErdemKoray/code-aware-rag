"""The sparse baseline beside the dense one (S09).

The dense results are not asked for again: that would need the embedding service, which sprint 09
does not use. They are read from the report sprint 08 wrote (`reports/dense-baseline.md`), whose
table of questions has, for each one, the rank of the first chunk of an expected file, how many of
the expected files were found, and the rank of the first chunk at an expected place. Those three
numbers are all the measures need.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from coderag.eval.retrieval import CUTOFFS, TOP_K, QuestionResult, hits_section
from coderag.index.store import Hit


@dataclass(frozen=True, slots=True)
class Outcome:
    """How one question went: the numbers of a row of the report's table."""

    id: str
    type: str
    file_rank: int | None
    files_found: int
    files_expected: int
    place_rank: int | None

    @property
    def found(self) -> bool:
        return self.file_rank is not None


def outcome_of(result: QuestionResult) -> Outcome:
    return Outcome(
        id=result.question.id,
        type=result.question.type.value,
        file_rank=result.file_rank,
        files_found=result.files_found,
        files_expected=len(result.question.expected_files),
        place_rank=result.place_rank,
    )


def _rank_of(cell: str) -> int | None:
    cell = cell.strip()
    return None if cell == "-" else int(cell)


def parse_outcomes(report: str) -> list[Outcome]:
    """The outcomes in the `| Id | Type | File rank | Files | Place rank | Question |` table."""
    outcomes = []
    inside = False
    for line in report.splitlines():
        if line.startswith("| Id | Type | File rank"):
            inside = True
            continue
        if not inside:
            continue
        if not line.startswith("|"):
            if outcomes:
                break
            continue
        cells = [cell.strip() for cell in line.split("|", 6)[1:6]]
        if cells[0].startswith("---") or cells[0].startswith(":--"):
            continue
        found, _, expected = cells[3].partition("/")
        outcomes.append(
            Outcome(
                id=cells[0],
                type=cells[1],
                file_rank=_rank_of(cells[2]),
                files_found=int(found),
                files_expected=int(expected),
                place_rank=_rank_of(cells[4]),
            )
        )
    if not outcomes:
        raise ValueError("no table of questions in the report")
    return outcomes


def _rate(count: int, total: int) -> str:
    return f"{count}/{total} ({count / total:.0%})" if total else "n/a"


def summary_rows(outcomes: Sequence[Outcome], k: int = TOP_K) -> list[tuple[str, str]]:
    """The measures of a baseline as (label, value): the same ones, in the same words, as the
    summary of the dense report."""
    total = len(outcomes)
    rows = []
    for cutoff in sorted({c for c in CUTOFFS if c <= k} | {k}):
        count = sum(1 for o in outcomes if o.file_rank is not None and o.file_rank <= cutoff)
        rows.append((f"Expected file in top {cutoff}", _rate(count, total)))
    reciprocal = [1 / o.file_rank if o.file_rank else 0.0 for o in outcomes]
    rows.append(
        ("Mean reciprocal rank of the first expected file", f"{sum(reciprocal) / total:.3f}")
    )
    places = sum(1 for o in outcomes if o.place_rank is not None)
    rows.append((f"Expected symbol or lines in top {k}", _rate(places, total)))
    every = sum(1 for o in outcomes if o.files_found == o.files_expected)
    rows.append((f"Every expected file in top {k}", _rate(every, total)))
    return rows


def _rank(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def render_comparison_report(
    sparse: Sequence[QuestionResult],
    dense: Sequence[Outcome],
    *,
    revision: str,
    collection: str,
    points: int,
    average_length: float,
    k: int = TOP_K,
) -> str:
    """A markdown report: sparse and dense side by side, then the hits of the sparse channel."""
    own = [outcome_of(r) for r in sparse]
    by_id = {o.id: o for o in dense}
    if set(by_id) != {o.id for o in own} or len(by_id) != len(dense):
        raise ValueError("the dense report and the golden questions do not have the same ids")
    before = [by_id[o.id] for o in own]  # in the order of the questions
    total = len(own)

    lines = [
        "# Sparse retrieval baseline, beside the dense one",
        "",
        f"The {total} golden questions asked of the sparse index alone: the words of the question "
        "against the words of the chunks (BM25 over code tokens), no dense search, no fusion, no "
        "rerank, no query rewriting. A question is *found* when a chunk of an expected file is "
        f"among the top {k}.",
        "",
        "The dense column is the baseline of sprint 08 (`reports/dense-baseline.md`), read from "
        "that report: the questions were not asked of the dense index again, because sprint 09 "
        "sends nothing to the embedding service.",
        "",
        f"- Repository: `{revision}`",
        f"- Collection `{collection}`: {points} points; the sparse weights use an average "
        f"document length of {average_length:.1f} tokens",
        "",
        "## Summary",
        "",
        "| Measure | Dense (S08) | Sparse |",
        "|---|---|---|",
    ]
    for (label, dense_value), (_, sparse_value) in zip(
        summary_rows(before, k), summary_rows(own, k), strict=True
    ):
        lines.append(f"| {label} | {dense_value} | {sparse_value} |")
    either = sum(1 for d, s in zip(before, own, strict=True) if d.found or s.found)
    lines.append(
        f"| Expected file in top {k} of at least one of the two | {_rate(either, total)} |  |"
    )

    lines += [
        "",
        "The last row is not a fusion: it counts the questions that one channel or the other "
        "finds, which is the most a fusion of the two could hope to find.",
        "",
        "### By question type",
        "",
        f"| Type | Questions | Dense: file in top {k} | Sparse: file in top {k} |",
        "|---|---:|---:|---:|",
    ]
    types = Counter(o.type for o in own)
    for kind in sorted(types):
        dense_found = sum(1 for o in before if o.type == kind and o.found)
        sparse_found = sum(1 for o in own if o.type == kind and o.found)
        lines.append(f"| {kind} | {types[kind]} | {dense_found} | {sparse_found} |")

    lines += [
        "",
        "## Questions",
        "",
        "`File rank` is the rank of the first chunk of an expected file, `Files` the expected "
        f"files found in the top {k} out of those expected, `Place rank` the rank of the first "
        "chunk that overlaps an expected line range (or is an expected symbol). D is dense, "
        "S is sparse.",
        "",
        "| Id | Type | File rank D | File rank S | Files D | Files S | Place rank D | "
        "Place rank S | Question |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for d, s, r in zip(before, own, sparse, strict=True):
        text = r.question.question
        text = text if len(text) <= 60 else text[:57] + "..."
        lines.append(
            f"| {s.id} | {s.type} | {_rank(d.file_rank)} | {_rank(s.file_rank)} "
            f"| {d.files_found}/{d.files_expected} | {s.files_found}/{s.files_expected} "
            f"| {_rank(d.place_rank)} | {_rank(s.place_rank)} | {text} |"
        )

    only_dense = [s.id for d, s in zip(before, own, strict=True) if d.found and not s.found]
    only_sparse = [s.id for d, s in zip(before, own, strict=True) if s.found and not d.found]
    neither = [s.id for d, s in zip(before, own, strict=True) if not d.found and not s.found]
    lines += [
        "",
        "### Where the two differ",
        "",
        f"- Found by dense only: {', '.join(only_dense) or 'none'}",
        f"- Found by sparse only: {', '.join(only_sparse) or 'none'}",
        f"- Found by neither: {', '.join(neither) or 'none'}",
    ]
    lines += hits_section(sparse, k)
    return "\n".join(lines) + "\n"


def read_queries(text: str) -> list[str]:
    """The queries of a file: one per line; empty lines and lines that begin with # are skipped."""
    queries = [line.strip() for line in text.splitlines()]
    return [query for query in queries if query and not query.startswith("#")]


def _cell(hit: Hit) -> str:
    name = hit.qualified_name or "<module>"
    test = " (test)" if hit.is_test else ""
    return f"`{hit.path}:{hit.start_line}-{hit.end_line}` {name} [{hit.kind}]{test}"


def render_side_by_side(
    queries: Sequence[str],
    sparse: Sequence[Sequence[Hit]],
    dense: Sequence[Sequence[Hit]] | None,
    limit: int = 5,
) -> str:
    """The first `limit` hits of the two channels for each query, in two columns.

    `dense` is None when the dense channel was not asked (it needs the embedding service); its
    column then says so.
    """
    lines = [
        "# Identifier queries: dense and sparse side by side",
        "",
        f"The top {limit} of each channel for queries that are a single identifier of the "
        "FastAPI clone. Dense is the vector search, sparse the word search (BM25 over code "
        "tokens); neither is combined with the other.",
        "",
    ]
    if dense is None:
        lines += [
            "**The dense column was not filled in:** a dense search embeds the query, which is a "
            "request to the embedding service, and sprint 09 sends none. Run "
            "`rag compare-queries --with-dense` to fill it in (a few tokens).",
            "",
        ]
    for number, query in enumerate(queries):
        lines += [f"## `{query}`", "", "| Rank | Dense | Sparse |", "|---:|---|---|"]
        for rank in range(limit):
            if dense is None:
                left = "not run"
            else:
                left = _cell(dense[number][rank]) if rank < len(dense[number]) else ""
            right = _cell(sparse[number][rank]) if rank < len(sparse[number]) else ""
            lines.append(f"| {rank + 1} | {left} | {right} |")
        lines.append("")
    lines.append("`(test)` marks a chunk of a test file.")
    return "\n".join(lines) + "\n"
