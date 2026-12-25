"""Two saved runs side by side: which questions were won and which were lost (S11).

A question is *won* when run B has a chunk of an expected file in its top `DEPTH` and run A has
not, *lost* when it is the other way round. When both have one, the rank of the first such chunk
says whether B is better or worse. Only the questions both runs asked are compared.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from coderag.eval.markdown import table
from coderag.eval.metrics import SOURCES, Metrics, breakdown, measure
from coderag.eval.run import TYPE_ORDER, EvalRun, QuestionRecord, measure_rows

WON, LOST, BETTER, WORSE, SAME = "won", "lost", "better", "worse", "same"


@dataclass(frozen=True, slots=True)
class Change:
    id: str
    type: str
    source: str
    question: str
    rank_a: int | None
    rank_b: int | None
    status: str


@dataclass(frozen=True, slots=True)
class Comparison:
    a: EvalRun
    b: EvalRun
    changes: tuple[Change, ...]  # every common question, in the order of run A
    only_in_a: tuple[str, ...]
    only_in_b: tuple[str, ...]
    warnings: tuple[str, ...]

    def with_status(self, *statuses: str) -> list[Change]:
        return [c for c in self.changes if c.status in statuses]

    def metrics(self) -> tuple[Metrics, Metrics]:
        """The measures of the common questions in A and in B."""
        common = {c.id for c in self.changes}
        return (
            measure([q.outcome for q in self.a.questions if q.id in common]),
            measure([q.outcome for q in self.b.questions if q.id in common]),
        )


def _status(rank_a: int | None, rank_b: int | None) -> str:
    if rank_a is None and rank_b is None:
        return SAME
    if rank_a is None:
        return WON
    if rank_b is None:
        return LOST
    if rank_b < rank_a:
        return BETTER
    return WORSE if rank_b > rank_a else SAME


def compare_runs(a: EvalRun, b: EvalRun) -> Comparison:
    by_id_b: dict[str, QuestionRecord] = {q.id: q for q in b.questions}
    changes = []
    for question in a.questions:
        other = by_id_b.get(question.id)
        if other is None:
            continue
        rank_a, rank_b = question.outcome.file_rank, other.outcome.file_rank
        changes.append(
            Change(
                id=question.id,
                type=question.type,
                source=question.source,
                question=question.question,
                rank_a=rank_a,
                rank_b=rank_b,
                status=_status(rank_a, rank_b),
            )
        )
    common = {c.id for c in changes}
    warnings = []
    if a.golden_sha256 != b.golden_sha256:
        warnings.append("the golden sets differ: only the questions both runs asked are compared")
    if a.repository != b.repository:
        warnings.append(f"the repositories differ: `{a.repository}` and `{b.repository}`")
    if a.depth != b.depth:
        warnings.append(f"the runs asked for {a.depth} and {b.depth} results per question")
    return Comparison(
        a=a,
        b=b,
        changes=tuple(changes),
        only_in_a=tuple(q.id for q in a.questions if q.id not in common),
        only_in_b=tuple(q.id for q in b.questions if q.id not in common),
        warnings=tuple(warnings),
    )


def _rank(rank: int | None) -> str:
    return "-" if rank is None else str(rank)


def _signed(value: float, digits: int) -> str:
    return f"{value:+.{digits}f}"


def _delta_rows(a: Metrics, b: Metrics) -> list[list[str]]:
    rows = []
    for (label, shown_a), (_, shown_b) in zip(measure_rows(a), measure_rows(b), strict=True):
        if label == "MRR" or label.startswith("Recall"):
            number_a, number_b = float(shown_a), float(shown_b)
            delta = _signed(number_b - number_a, 3)
        else:  # "3/30 (10%)": the count is what moves
            count_a, count_b = int(shown_a.split("/")[0]), int(shown_b.split("/")[0])
            delta = f"{count_b - count_a:+d}"
        rows.append([label, shown_a, shown_b, delta])
    return rows


def _changes_table(changes: Sequence[Change]) -> str:
    rows = []
    for c in changes:
        text = c.question if len(c.question) <= 80 else c.question[:77] + "..."
        rows.append([c.id, c.type, c.source, _rank(c.rank_a), _rank(c.rank_b), text])
    return table(
        ["Id", "Type", "Answer in", "Rank in A", "Rank in B", "Question"],
        rows,
        left=(0, 1, 2, 5),
    )


def _label(name: str, run: EvalRun) -> str:
    state = f"{run.commit[:7]}{'+' if run.dirty else ''}"
    return f"**{name}**: `{run.run_id}` ({run.mode}, code {state}, {run.created_at})"


def render_comparison(comparison: Comparison) -> str:
    a, b = comparison.a, comparison.b
    metrics_a, metrics_b = comparison.metrics()
    total = len(comparison.changes)
    lines = [
        "# Evaluation comparison",
        "",
        _label("A", a),
        "",
        _label("B", b),
        "",
        f"{total} questions asked by both. Won: a chunk of an expected file is in the top "
        f"{min(a.depth, b.depth)} of B and not of A. Lost: the other way round.",
    ]
    for warning in comparison.warnings:
        lines += ["", f"> Warning: {warning}."]
    if comparison.only_in_a or comparison.only_in_b:
        lines += [
            "",
            f"Only in A: {', '.join(comparison.only_in_a) or 'none'}. "
            f"Only in B: {', '.join(comparison.only_in_b) or 'none'}.",
        ]
    lines += ["", "## Summary", ""]
    lines.append(
        table(["Measure", "A", "B", "B - A"], _delta_rows(metrics_a, metrics_b), left=(0,))
    )
    counts = {s: len(comparison.with_status(s)) for s in (WON, LOST, BETTER, WORSE, SAME)}
    both = counts[BETTER] + counts[WORSE] + sum(1 for c in comparison.with_status(SAME) if c.rank_a)
    neither = sum(1 for c in comparison.with_status(SAME) if c.rank_a is None)
    lines += [
        "",
        f"Won {counts[WON]}, lost {counts[LOST]}; of those found by both, better rank "
        f"{counts[BETTER]}, worse rank {counts[WORSE]}, same rank or missed by both "
        f"{counts[SAME]}.",
        "",
        f"Found by both: {both}. Only by A: {counts[LOST]}. Only by B: {counts[WON]}. "
        f"By neither: {neither}. By at least one: {total - neither} of {total}.",
    ]
    for title, key, order in (
        ("By question type", lambda o: o.type, TYPE_ORDER),
        ("By where the answer is", lambda o: o.source, SOURCES),
    ):
        outcomes_a = [q.outcome for q in a.questions if q.id in {c.id for c in comparison.changes}]
        outcomes_b = [q.outcome for q in b.questions if q.id in {c.id for c in comparison.changes}]
        groups_a = dict(breakdown(outcomes_a, key, order))
        groups_b = dict(breakdown(outcomes_b, key, order))
        rows = [
            [
                str(name),
                str(groups_a[name].questions),
                f"{groups_a[name].hit_count(10)} -> {groups_b[name].hit_count(10)}",
                f"{groups_a[name].recall(10):.3f} -> {groups_b[name].recall(10):.3f}",
                f"{groups_a[name].mrr:.3f} -> {groups_b[name].mrr:.3f}",
            ]
            for name in order
            if name in groups_a
        ]
        lines += ["", f"### {title}", ""]
        lines.append(
            table(
                [title.split(" by ")[-1].capitalize(), "Questions", "Hit@10", "Recall@10", "MRR"],
                rows,
            )
        )
    for title, statuses in (
        ("Questions won", (WON,)),
        ("Questions lost", (LOST,)),
        ("Better rank in B", (BETTER,)),
        ("Worse rank in B", (WORSE,)),
    ):
        picked = comparison.with_status(*statuses)
        lines += ["", f"## {title} ({len(picked)})", ""]
        lines.append(_changes_table(picked) if picked else "None.")
    return "\n".join(lines) + "\n"
