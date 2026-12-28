"""The ablation report, made from the saved runs of the configurations alone (S18).

Nothing here asks a model or reads the clock, so the same runs give the same text. The findings in
words are not generated: they are read from a file and added at the end.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from coderag.eval.ablation import AblationConfig
from coderag.eval.answers import AnswerRecord
from coderag.eval.markdown import table
from coderag.eval.metrics import CUTOFFS
from coderag.eval.run import EvalRun
from coderag.eval.stats import Difference, mean, paired_difference

# The neighbours whose difference is what one change adds, and the ends of the whole chain.
STEPS = (
    ("1", "2", "AST chunks instead of fixed-size"),
    ("2", "3", "adding the sparse channel (hybrid)"),
    ("3", "4", "adding graph expansion"),
    ("4", "5", "adding the reranker"),
    ("1", "4", "all three together (the default against the baseline)"),
    ("1b", "2b", "AST chunks instead of fixed-size, budget filled"),
    ("2b", "3b", "adding the sparse channel, budget filled"),
    ("4", "3b", "more search results instead of graph additions"),
)
SHALLOW, DEEP = CUTOFFS
Values = Callable[[EvalRun], dict[str, float]]  # question id -> value


@dataclass(frozen=True, slots=True)
class Measured:
    config: AblationConfig
    run: EvalRun

    @property
    def records(self) -> tuple[AnswerRecord, ...]:
        assert self.run.answers is not None
        return self.run.answers.records


def scores_of(run: EvalRun, criterion: str) -> dict[str, float]:
    """The judged scores (the mean of the judge's repeats); a question whose judgements could
    not be read has none."""
    assert run.answers is not None
    return {
        record.id: score
        for record in run.answers.records
        if (score := record.mean_score(criterion)) is not None
    }


def _context_recall(run: EvalRun) -> dict[str, float]:
    assert run.answers is not None
    return {record.id: record.context_recall for record in run.answers.records}


def _points(run: EvalRun) -> dict[str, float]:
    assert run.answers is not None
    return {record.id: record.context_points or 0.0 for record in run.answers.records}


# The measures whose differences are shown, with the value of every question.
PAIRED: tuple[tuple[str, Values], ...] = (
    (f"Recall@{DEEP}", lambda run: {o.id: o.recall(DEEP) for o in run.outcomes}),
    ("MRR", lambda run: {o.id: o.reciprocal_rank for o in run.outcomes}),
    ("Context recall", _context_recall),
    ("Key points in context", _points),
    ("Correctness", lambda run: scores_of(run, "correctness")),
)


def paired(values: Values, old: EvalRun, new: EvalRun) -> Difference | None:
    """The difference over the questions both runs have a value for."""
    before, after = values(old), values(new)
    both = [key for key in before if key in after]
    return paired_difference([before[k] for k in both], [after[k] for k in both])


def _mean(values: dict[str, float]) -> float | None:
    return mean(list(values.values()))


def _number(value: float | None, digits: int = 3) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _summary_row(measured: Measured) -> list[str]:
    run, metrics = measured.run, measured.run.metrics
    tokens = mean([float(r.context_tokens) for r in measured.records])
    return [
        f"{measured.config.key}. {measured.config.name}",
        f"{metrics.hit_count(SHALLOW)}/{metrics.questions}",
        f"{metrics.hit_count(DEEP)}/{metrics.questions}",
        _number(metrics.recall(DEEP)),
        _number(metrics.mrr),
        _number(_mean(_context_recall(run))),
        _number(_mean(_points(run))),
        "n/a" if tokens is None else f"{tokens:,.0f}",
        _number(_mean(scores_of(run, "correctness")), 2),
    ]


def summary_table(rows: Sequence[Measured]) -> str:
    headers = [
        "Configuration",
        f"Hit@{SHALLOW}",
        f"Hit@{DEEP}",
        f"Recall@{DEEP}",
        "MRR",
        "Context recall",
        "Key points in context",
        "Context tokens",
        "Correctness (1-5)",
    ]
    return table(headers, [_summary_row(row) for row in rows])


def difference_text(found: Difference | None) -> str:
    if found is None:
        return "n/a"
    return f"{found.mean:+.3f} [{found.low:+.3f}, {found.high:+.3f}]"


def _contributions(by_key: Mapping[str, Measured]) -> list[str]:
    rows: list[list[str]] = []
    counts: list[list[str]] = []
    for before, after, label in STEPS:
        if before not in by_key or after not in by_key:
            continue
        old, new = by_key[before].run, by_key[after].run
        step = f"{before} → {after}: {label}"
        found = [paired(values, old, new) for _, values in PAIRED]
        rows.append([step, *(difference_text(item) for item in found)])
        hits = new.metrics.hit_count(DEEP) - old.metrics.hit_count(DEEP)
        correctness = found[-1]
        if correctness is not None:
            counts.append(
                [
                    step,
                    f"{hits:+d}",
                    str(correctness.better),
                    str(correctness.worse),
                    str(correctness.pairs - correctness.better - correctness.worse),
                ]
            )
    if not rows:
        return []
    return [
        "## What each step adds",
        "Mean paired difference over the questions, with the 95% bootstrap interval "
        "(10,000 resamples, fixed seed). An interval that holds 0 does not tell the two apart.",
        table(["Step", *(name for name, _ in PAIRED)], rows),
        table(["Step", f"Questions hit@{DEEP}", "Correctness higher", "lower", "same"], counts),
    ]


def correctness_by_type(rows: Sequence[Measured]) -> list[str]:
    types = list(dict.fromkeys(record.type for record in rows[0].records))
    body = []
    for row in rows:
        cells = [f"{row.config.key}. {row.config.name}"]
        for kind in types:
            scores = [
                score
                for r in row.records
                if r.type == kind and (score := r.mean_score("correctness")) is not None
            ]
            cells.append(_number(mean(scores), 2))
        body.append(cells)
    return [
        "## Correctness by question type",
        table(["Configuration", *types], body),
    ]


def other_measures(rows: Sequence[Measured]) -> list[str]:
    body = []
    for row in rows:
        causes = [record.cause for record in row.records]
        invalid = sum(record.invalid_citations for record in row.records)
        cited = sum(len(record.citations) for record in row.records)
        not_found = sum(record.status == "NOT_FOUND" for record in row.records)
        unscored = len(row.records) - len(scores_of(row.run, "correctness"))
        body.append(
            [
                f"{row.config.key}. {row.config.name}",
                _number(_mean(scores_of(row.run, "groundedness")), 2),
                _number(_mean(scores_of(row.run, "citations")), 2),
                f"{invalid}/{cited}",
                str(not_found),
                str(causes.count("search")),
                str(causes.count("generation")),
                str(unscored),
            ]
        )
    headers = [
        "Configuration",
        "Groundedness",
        "Citation score",
        "Invalid citations",
        "Said not found",
        "Search failures",
        "Generation failures",
        "Unscored",
    ]
    return [
        "## Other answer measures",
        "A failure is an answer with correctness 3 or less: a search failure when less than half "
        "of its key points had their code in the context, a generation failure otherwise. The "
        "groundedness and citation scores are saturated on this set "
        "([judge-reliability.md](judge-reliability.md)).",
        table(headers, body),
    ]


def _limits(questions: int, model: str, judges: Sequence[str]) -> list[str]:
    return [
        "## Limits",
        "\n".join(
            [
                f"- **{questions} questions about one repository.** A difference of a few "
                "questions is within the noise; read the intervals, not the last digit.",
                "- **The settings were chosen on the same questions.** The fusion weights, the "
                "test weight, the number of results and of graph additions, the token budget and "
                "the reranker's candidates were all tuned on this golden set (sprints 12 to 14), "
                "so the configurations that use them are favoured over the baseline, which was "
                "not tuned at all. These questions are not held out; a held-out set came in "
                "sprint 19 ([heldout.md](heldout.md)).",
                f"- **The judge is of the same family as the writer.** Answers are by `{model}`, "
                f"judged by `{', '.join(judges)}`, and a Claude model also wrote the key points. "
                "One scoring per answer; scoring the same answers twice agreed with a weighted "
                "kappa of about 0.92 ([judge-reliability.md](judge-reliability.md)). No human "
                "scored anything.",
                "- **One baseline.** Fixed-size chunks of about 500 tokens without overlap; "
                "another size, an overlap or a splitter that looks for blank lines could do "
                "better.",
            ]
        ),
    ]


def render_ablation(rows: Sequence[Measured], commentary: str | None = None) -> str:
    """The report of the measured configurations, in the order given."""
    if not rows:
        raise ValueError("no configuration was measured")
    first = rows[0].run
    assert first.answers is not None
    answers = first.answers
    main = [row for row in rows if not row.config.fill]
    control = [row for row in rows if row.config.fill]
    budget = answers.settings["context_budget"]
    parts = [
        "# Ablation",
        f"The {first.golden_questions} golden questions asked of each configuration: retrieval "
        "measures on the 10 results of its search, a context packed within "
        f"{budget} tokens, an answer by `{answers.model}` from that context and a score by the "
        f"judge (`{', '.join(answers.judges)}`). Made by `rag ablation`; the runs are in "
        "[eval/ablation/](eval/ablation/).",
        f"- Repository: `{first.repository}`\n- Golden set: sha256 `{first.golden_sha256[:16]}`",
    ]
    if main:
        parts += ["## Results", summary_table(main)]
        parts.append(
            f"Hit@k and recall@{DEEP} are about the files of the first k chunks; context recall "
            "is the share of the expected files with a block in the context; key points in "
            "context is the share of a correct answer's facts whose code is there."
        )
    if control:
        parts += [
            "## Control: the same amount of text",
            "Without the graph a context holds the first 10 results only, so fixed-size chunks "
            "bring about twice the text of AST chunks. Here the budget is filled with results. "
            "`3b` was added after the first results were seen.",
            summary_table(control),
        ]
    parts += _contributions({row.config.key: row for row in rows})
    parts += correctness_by_type(rows)
    parts += other_measures(rows)
    parts += _limits(first.golden_questions, answers.model, answers.judges)
    if commentary and commentary.strip():
        parts.append(commentary.strip())
    return "\n\n".join(parts) + "\n"
