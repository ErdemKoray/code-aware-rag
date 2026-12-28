"""How far the judge can be trusted, without a human's scores (S17).

Three checks, all computed from a saved run:

1. **Consistency**: the same answers scored twice by the same judge (`repeat` 1 and 2). A judge
   that cannot repeat itself measures noise.
2. **Agreement between judges**: the same answers scored by two models (a small and a large one).
   They share a family with the answering model, so agreement does not prove they are right; it
   shows whether the score depends on which judge is asked.
3. **The judge against signals that need no model**: correctness against the share of key points
   whose terms the answer mentions; groundedness against the share of citations that are not
   valid; citations against the share that are valid; and, for correctness, against whether the
   code that answers was in the context at all.

Each is a number with a threshold (`THRESHOLDS`) the sprint notes defend. A rubric that fails a
check is changed and the answers are judged again; the change and the numbers are written down.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from coderag.eval.answers import AnswerRecord, AnswerSection
from coderag.eval.judge import CRITERIA
from coderag.eval.markdown import table
from coderag.eval.stats import Agreement, agreement, mean, spearman

# What counts as good enough. Consistency and agreement: quadratic weighted kappa and the share of
# scores that differ by at most one. Signals: Spearman correlation (sign as expected).
THRESHOLDS = {"kappa": 0.6, "within_one": 0.85, "rho": 0.3}


def _pairs(
    records: Sequence[AnswerRecord],
    criterion: str,
    first: tuple[str | None, int],
    second: tuple[str | None, int],
) -> tuple[list[int], list[int]]:
    a: list[int] = []
    b: list[int] = []
    for record in records:
        x = record.score(criterion, *first)
        y = record.score(criterion, *second)
        if x is not None and y is not None:
            a.append(x)
            b.append(y)
    return a, b


def consistency(section: AnswerSection) -> dict[str, Agreement | None]:
    """Repeat 1 against repeat 2 of the first judge, per criterion."""
    judge = section.judges[0]
    return {
        criterion: agreement(*_pairs(section.records, criterion, (judge, 1), (judge, 2)))
        for criterion in CRITERIA
    }


def judge_agreement(section: AnswerSection, first: str, second: str) -> dict[str, Agreement | None]:
    return {
        criterion: agreement(*_pairs(section.records, criterion, (first, 1), (second, 1)))
        for criterion in CRITERIA
    }


@dataclass(frozen=True, slots=True)
class SignalCorrelation:
    criterion: str
    signal: str
    expected: str  # "positive" or "negative"
    pairs: int
    rho: float | None

    @property
    def holds(self) -> bool | None:
        if self.rho is None:
            return None
        return (
            self.rho >= THRESHOLDS["rho"]
            if self.expected == "positive"
            else self.rho <= -THRESHOLDS["rho"]
        )


def _valid_share(record: AnswerRecord) -> float | None:
    total = len(record.citations)
    return (total - record.invalid_citations) / total if total else None


def signal_correlations(
    section: AnswerSection, judge: str | None = None
) -> list[SignalCorrelation]:
    records = section.records
    rows: list[SignalCorrelation] = []

    def add(criterion: str, signal: str, expected: str, values: list[tuple[int, float]]) -> None:
        rho = spearman([v[0] for v in values], [v[1] for v in values])
        rows.append(SignalCorrelation(criterion, signal, expected, len(values), rho))

    def collect(criterion: str, signal) -> list[tuple[int, float]]:
        out = []
        for record in records:
            score = record.score(criterion, judge)
            value = signal(record)
            if score is not None and value is not None:
                out.append((score, float(value)))
        return out

    add(
        "correctness",
        "key points mentioned (share)",
        "positive",
        collect("correctness", lambda r: r.coverage if r.status != "NO_CONTEXT" else None),
    )
    add(
        "correctness",
        "expected files in the context (share)",
        "positive",
        collect("correctness", lambda r: r.context_recall),
    )
    add(
        "correctness",
        "key points whose code is in the context (share)",
        "positive",
        collect("correctness", lambda r: r.context_points),
    )
    add(
        "groundedness",
        "identifiers in backticks that are in the context (share)",
        "positive",
        collect("groundedness", lambda r: r.identifier_share),
    )
    add(
        "groundedness",
        "invalid citations (share of the answer's citations)",
        "negative",
        collect(
            "groundedness",
            lambda r: None if not r.citations else r.invalid_citations / len(r.citations),
        ),
    )
    add(
        "citations",
        "valid citations (share of the answer's citations)",
        "positive",
        collect("citations", _valid_share),
    )
    add(
        "citations",
        "answer without any citation (0 or 1)",
        "negative",
        collect("citations", lambda r: float(r.uncited)),
    )
    return rows


def _fmt(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _agreement_rows(results: dict[str, Agreement | None]) -> list[list[str]]:
    rows = []
    for criterion, item in results.items():
        if item is None:
            rows.append([criterion, "0", "-", "-", "-", "-", "-"])
            continue
        rows.append(
            [
                criterion,
                str(item.pairs),
                f"{item.exact:.0%}",
                f"{item.within_one:.0%}",
                _fmt(item.mean_abs_diff),
                _fmt(item.kappa),
                _fmt(item.rho),
            ]
        )
    return rows


AGREEMENT_HEAD = [
    "Criterion",
    "Answers",
    "Same score",
    "Within 1",
    "Mean abs diff",
    "Kappa (w)",
    "Spearman",
]


def render_reliability(label: str, section: AnswerSection) -> list[str]:
    """The markdown of the three checks for one run."""
    lines = [
        f"## {label}",
        "",
        f"Answers by `{section.model}`; judges: "
        + ", ".join(f"`{j}`" for j in section.judges)
        + ".",
        "",
    ]
    if section.repeats >= 2:
        lines += [
            f"### Consistency: `{section.judges[0]}` scored the same answers twice",
            "",
            table(AGREEMENT_HEAD, _agreement_rows(consistency(section)), left=(0,)),
            "",
        ]
    for other in section.judges[1:]:
        lines += [
            f"### Agreement: `{section.judges[0]}` and `{other}` on the same answers",
            "",
            table(
                AGREEMENT_HEAD,
                _agreement_rows(judge_agreement(section, section.judges[0], other)),
                left=(0,),
            ),
            "",
        ]
    for judge in section.judges:
        rows = []
        for item in signal_correlations(section, judge):
            holds = {True: "yes", False: "no", None: "n/a"}[item.holds]
            rows.append(
                [item.criterion, item.signal, item.expected, str(item.pairs), _fmt(item.rho), holds]
            )
        lines += [
            f"### `{judge}` against signals that need no model",
            "",
            table(
                [
                    "Criterion",
                    "Signal",
                    "Expected sign",
                    "Answers",
                    "Spearman",
                    f"|rho| >= {THRESHOLDS['rho']}",
                ],
                rows,
                left=(0, 1, 2),
            ),
            "",
        ]
    return lines


def render_reliability_report(runs: Sequence[tuple[str, AnswerSection]]) -> str:
    """The reliability of the judge in the saved runs, as one markdown document."""
    lines = [
        "# Judge reliability",
        "",
        "How far the LLM judge can be trusted, computed from saved runs with no human scores. "
        "Consistency and agreement are the quadratic weighted kappa (agreement beyond chance, "
        "close misses count less) and the share of scores at most one point apart; the signals "
        "that need no model are compared by Spearman rank correlation. Thresholds: kappa >= "
        f"{THRESHOLDS['kappa']}, within one >= {THRESHOLDS['within_one']:.0%}, |rho| >= "
        f"{THRESHOLDS['rho']}.",
        "",
        "The judges and the answering model are all Claude models: a judge may prefer the "
        "wording or the habits of its own family, and agreement between two Claude judges does not "
        "show that either is right. The signals that need no model are the check against that.",
        "",
    ]
    for label, section in runs:
        lines += render_reliability(label, section)
    return "\n".join(lines).rstrip("\n") + "\n"


def means(section: AnswerSection, judge: str | None = None) -> dict[str, float | None]:
    return {
        c: mean([s for r in section.records if (s := r.score(c, judge)) is not None])
        for c in CRITERIA
    }
