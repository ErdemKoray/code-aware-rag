"""The answer part of an evaluation report (S17): scores by criterion, by question type and by
where the answer is, the searches and generations that went wrong, and every answer."""

from collections import Counter
from collections.abc import Callable, Sequence

from coderag.eval.answers import AnswerRecord, AnswerSection
from coderag.eval.judge import CRITERIA
from coderag.eval.markdown import table
from coderag.eval.stats import mean

TYPE_ORDER = ("definition", "how_it_works", "flow", "dependencies", "multi_file")
SOURCE_ORDER = ("source", "tests", "mixed")
LOWEST = 5


def _fmt(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _scores(records: Sequence[AnswerRecord], criterion: str) -> list[int]:
    return [s for r in records if (s := r.score(criterion)) is not None]


def _row(name: str, records: Sequence[AnswerRecord]) -> list[str]:
    answered = [r for r in records if r.status != "NO_CONTEXT"]
    return [
        name,
        str(len(records)),
        *[_fmt(mean(_scores(records, c))) for c in CRITERIA],
        _fmt(mean([r.coverage for r in answered])),
        _fmt(mean([r.context_recall for r in answered])),
        f"{sum(r.place_in_context for r in answered)}/{len(answered)}",
        _fmt(mean([r.context_points for r in answered if r.context_points is not None])),
    ]


GROUP_HEAD = [
    "",
    "Questions",
    "Correctness",
    "Groundedness",
    "Citations",
    "Key points",
    "Files in context",
    "Place in context",
    "Points' code in context",
]


def _groups(
    records: Sequence[AnswerRecord], key: Callable[[AnswerRecord], str], order: Sequence[str]
) -> str:
    rows = [_row(name, [r for r in records if key(r) == name]) for name in order]
    rows = [row for row in rows if row[1] != "0"]
    head = list(GROUP_HEAD)
    return table(head, [*rows, _row("**all**", records)], left=(0,))


def lowest(section: AnswerSection, count: int = LOWEST) -> list[AnswerRecord]:
    """The answers with the lowest scores: correctness first, then the other two together."""

    def key(record: AnswerRecord) -> tuple[float, float, str]:
        correctness = record.score("correctness")
        rest = [record.score("groundedness"), record.score("citations")]
        return (
            correctness if correctness is not None else 6,
            sum(s for s in rest if s is not None),
            record.id,
        )

    return sorted((r for r in section.records if r.score("correctness") is not None), key=key)[
        :count
    ]


def _distribution(records: Sequence[AnswerRecord], criterion: str) -> str:
    counts = Counter(_scores(records, criterion))
    return " / ".join(str(counts.get(score, 0)) for score in range(1, 6))


def render_answers(section: AnswerSection) -> list[str]:
    records = section.records
    judge = section.judges[0]
    unreadable = sum(1 for r in records if r.status != "NO_CONTEXT" and r.judged() is None)
    lines = [
        "## Answer quality",
        "",
        f"Every question was answered by `{section.model}` from the context `rag ask` builds "
        f"(hybrid search, graph expansion, {section.settings.get('context_budget', '?')} token "
        f"budget) and scored 1 to 5 by `{judge}` on three criteria: **correctness** (the key "
        "points of the question are stated, nothing wrong), **groundedness** (every claim is in "
        "the context) and **citations** (claims are cited and the cited lines show them). The "
        "judge reads the context, the key points and the answer, not the citation checker's "
        "verdict.",
        "",
        f"- Judge: `{judge}`"
        + (
            f", scored {section.repeats} times (the report uses the first)"
            if section.repeats > 1
            else ""
        )
        + (
            "; also judged by " + ", ".join(f"`{j}`" for j in section.judges[1:])
            if len(section.judges) > 1
            else ""
        ),
        f"- Spent by this run: ${section.paid_usd:.4f} "
        f"(answers ${section.paid_for_answers_usd:.4f}, "
        f"judging ${section.paid_for_judging_usd:.4f})",
    ]
    for key in sorted(section.settings):
        lines.append(f"- {key}: `{section.settings[key]}`")
    if unreadable:
        lines.append(
            f"- **{unreadable} answers have no readable judgement** (left out of the means)"
        )
    answered = [r for r in records if r.status != "NO_CONTEXT"]
    citations = sum(len(r.citations) for r in answered)
    invalid = sum(r.invalid_citations for r in answered)
    status = Counter(r.status for r in records)
    lines += [
        "",
        "### Summary",
        "",
        table(
            ["Criterion", "Mean", "Scores 1 / 2 / 3 / 4 / 5", "4 or 5"],
            [
                [
                    c,
                    _fmt(mean(_scores(records, c))),
                    _distribution(records, c),
                    f"{sum(s >= 4 for s in _scores(records, c))}/{len(_scores(records, c))}",
                ]
                for c in CRITERIA
            ],
            left=(0,),
        ),
        "",
        f"Status: {', '.join(f'{k} {v}' for k, v in sorted(status.items()))}. "
        f"Citations: {citations} in all, {invalid} not valid by the checker; "
        f"{sum(r.uncited for r in answered)} answers say they found something and cite nothing. "
        f"Key points mentioned (share whose terms the answer names): "
        f"{_fmt(mean([r.coverage for r in answered]))}. "
        f"Expected files in the context: {_fmt(mean([r.context_recall for r in answered]))}; "
        f"an expected place in the context for "
        f"{sum(r.place_in_context for r in answered)}/{len(answered)} questions.",
        "",
        "### By question type",
        "",
        _groups(records, lambda r: r.type, TYPE_ORDER),
        "",
        "### By where the answer is",
        "",
        _groups(records, lambda r: r.source, SOURCE_ORDER),
        "",
        "Key points: the share of the key points whose terms the answer names. Files in context: "
        "the share of the expected files with a block in the context. Place in context: questions "
        "where a block holds an expected symbol or overlaps an expected line range.",
        "",
    ]
    causes = Counter(r.cause for r in records)
    lines += [
        "### When an answer goes wrong",
        "",
        "An answer with correctness 3 or less is a **search** failure when less than half of the "
        "key points have their code in the context (at least half of the cited lines are in a "
        "block), and a **generation** failure when most of it was there and the answer is still "
        "not right.",
        "",
        table(
            ["Cause", "Answers"],
            [[name, str(causes.get(name, 0))] for name in ("ok", "search", "generation")],
            left=(0,),
        ),
        "",
        f"### The {LOWEST} lowest scored answers",
        "",
    ]
    for record in lowest(section):
        scores = " / ".join(str(record.score(c)) for c in CRITERIA)
        item = record.judged()
        lines += [
            f"**{record.id}** ({record.type}, {record.source}): correctness / groundedness / "
            f"citations = {scores}; cause by the rule: {record.cause}; key points' code in "
            f"context {sum(record.points_in_context)}/{len(record.points_in_context)}; "
            f"files in context "
            f"{sum(record.expected_files_in_context)}/{len(record.expected_files_in_context)}; "
            f"place in context: {'yes' if record.place_in_context else 'no'}",
            "",
        ]
        if item is not None:
            for c in CRITERIA:
                lines.append(f"- {c}: {item.reasons.get(c, '')}")
            lines.append("")
    lines += [
        "### Per question",
        "",
        table(
            [
                "Id",
                "Type",
                "Status",
                "Corr.",
                "Ground.",
                "Cit.",
                "Key pts",
                "Files ctx",
                "Place",
                "Cited ok/total",
                "Cause",
            ],
            [
                [
                    r.id,
                    r.type,
                    r.status,
                    *[str(r.score(c) or "-") for c in CRITERIA],
                    f"{sum(r.points_mentioned)}/{len(r.points_mentioned)}",
                    f"{sum(r.expected_files_in_context)}/{len(r.expected_files_in_context)}",
                    "yes" if r.place_in_context else "no",
                    f"{len(r.citations) - r.invalid_citations}/{len(r.citations)}",
                    r.cause,
                ]
                for r in records
            ],
            left=(0, 1, 2, 10),
        ),
        "",
        "## Answers",
    ]
    for r in records:
        lines += ["", f"### {r.id} ({r.status}, {r.model})", "", r.answer or "(no answer)", ""]
        item = r.judged()
        if item is not None and item.scores is not None:
            lines.append(
                "Judge: "
                + "; ".join(f"{c} {item.scores[c]}: {item.reasons.get(c, '')}" for c in CRITERIA)
            )
    lines.append("")
    return lines
