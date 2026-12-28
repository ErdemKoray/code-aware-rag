"""The held-out evaluation: which settings become the defaults (S19).

Four settings of the default pipeline are measured on questions that no setting was chosen on
(`eval/heldout.jsonl`): as it is, with the budget filled, with the reranker, with both. The rule
that reads the result is `decide`, committed before the measurement was run.
"""

import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from coderag.eval.ablation import AblationConfig
from coderag.eval.ablation_report import (
    PAIRED,
    Measured,
    correctness_by_type,
    difference_text,
    other_measures,
    paired,
    scores_of,
    summary_table,
)
from coderag.eval.markdown import table
from coderag.eval.stats import Difference, mean, paired_difference

# In the order of what a question costs: nothing new, more text for the model, one more request
# with its wait, both. The rule below prefers the earlier of two it cannot tell apart.
HELDOUT_CONFIGS = (
    AblationConfig("A", "default", "ast", "hybrid", graph=True),
    AblationConfig("B", "budget filled", "ast", "hybrid", graph=True, top_up=True),
    AblationConfig("C", "rerank", "ast", "hybrid", graph=True, rerank=True),
    AblationConfig(
        "D", "rerank + budget filled", "ast", "hybrid", graph=True, rerank=True, top_up=True
    ),
)
BASE = HELDOUT_CONFIGS[0].key
CANDIDATES = tuple(config.key for config in HELDOUT_CONFIGS[1:])

RULE = """\
- **Measure:** the paired difference of correctness over the questions, a question's score being \
the mean of the judge's scorings; 95% bootstrap interval (10,000 resamples, fixed seed). A \
comparison *passes* when the whole interval is above 0.
- **Candidates:** B, C and D are each compared with the default A. If none passes, the defaults \
stay.
- **Several pass:** start with the cheapest that passed (B, then C, then D); move to a dearer one \
that passed only if it also passes against the one held.
- Nothing else decides: retrieval, context and type measures are reported, not used. The three \
comparisons are not corrected for being three."""


@dataclass(frozen=True, slots=True)
class Comparison:
    new: str
    old: str
    difference: Difference | None  # None: no question was scored in both

    @property
    def passes(self) -> bool:
        return self.difference is not None and self.difference.low > 0


@dataclass(frozen=True, slots=True)
class Decision:
    chosen: str
    comparisons: tuple[Comparison, ...]  # in the order the rule made them


def _compare(scores: Mapping[str, Mapping[str, float]], new: str, old: str) -> Comparison:
    both = [question for question in scores[old] if question in scores[new]]
    difference = paired_difference([scores[old][q] for q in both], [scores[new][q] for q in both])
    return Comparison(new, old, difference)


def decide(scores: Mapping[str, Mapping[str, float]]) -> Decision:
    """The rule of `RULE` on the correctness of every question for A, B, C and D."""
    comparisons = [_compare(scores, key, BASE) for key in CANDIDATES]
    passing = [item.new for item in comparisons if item.passes]
    chosen = passing[0] if passing else BASE
    for key in passing[1:]:
        step = _compare(scores, key, chosen)
        comparisons.append(step)
        if step.passes:
            chosen = key
    return Decision(chosen, tuple(comparisons))


def _label(key: str) -> str:
    return next(f"{c.key} ({c.name})" for c in HELDOUT_CONFIGS if c.key == key)


def _context_tokens(row: Measured) -> dict[str, float]:
    return {record.id: float(record.context_tokens) for record in row.records}


def _differences(by_key: Mapping[str, Measured]) -> list[str]:
    pairs = [(key, BASE) for key in CANDIDATES] + [("D", "B"), ("D", "C")]
    rows, counts = [], []
    for new, old in pairs:
        before, after = by_key[old], by_key[new]
        label = f"{new} − {old}"
        found = [paired(values, before.run, after.run) for _, values in PAIRED]
        tokens_before, tokens_after = _context_tokens(before), _context_tokens(after)
        extra = mean([tokens_after[k] - tokens_before[k] for k in tokens_before])
        rows.append([label, *(difference_text(item) for item in found), f"{extra or 0:+,.0f}"])
        correctness = found[-1]
        if correctness is not None:
            same = correctness.pairs - correctness.better - correctness.worse
            counts.append([label, str(correctness.better), str(correctness.worse), str(same)])
    return [
        "## Differences",
        "Mean paired difference over the questions, with the 95% bootstrap interval. `D − B` and "
        "`D − C` are shown for what the second change adds to the first.",
        table(["", *(name for name, _ in PAIRED), "Context tokens"], rows),
        table(["", "Correctness higher", "lower", "same"], counts),
    ]


def _decision_text(decision: Decision) -> list[str]:
    lines = [
        f"- {item.new} − {item.old}: {difference_text(item.difference)}: "
        f"{'passes' if item.passes else 'does not pass'}"
        for item in decision.comparisons
    ]
    outcome = (
        "**No candidate passed: the defaults stay.**"
        if decision.chosen == BASE
        else f"**Chosen: {_label(decision.chosen)}.**"
    )
    return ["## Decision", "\n".join(lines), outcome]


def _flow(rows: Sequence[Measured]) -> list[str]:
    """The flow questions one by one: they were the weakest type on the golden set."""
    ids = [record.id for record in rows[0].records if record.type == "flow"]
    if not ids:
        return []
    records = [{record.id: record for record in row.records} for row in rows]
    body = []
    for question in ids:
        cells = [question]
        for by_id in records:
            record = by_id[question]
            score = record.mean_score("correctness")
            share = record.context_points
            cells.append(
                f"{'n/a' if score is None else f'{score:.1f}'} "
                f"({'n/a' if share is None else f'{share:.2f}'})"
            )
        body.append(cells)
    return [
        "## Flow questions",
        "Correctness, and in brackets the share of the key points whose code was in the context.",
        table(["Question", *(_label(row.config.key) for row in rows)], body),
    ]


def _costs(rows: Sequence[Measured]) -> list[str]:
    body = []
    for row in rows:
        settings = row.run.settings
        prices = [r.cost_usd for r in row.records if r.cost_usd is not None]
        tokens = settings.get("rerank_call_tokens_mean")
        p50, p95 = settings.get("rerank_latency_p50_ms"), settings.get("rerank_latency_p95_ms")
        body.append(
            [
                _label(row.config.key),
                f"{statistics.fmean(r.context_tokens for r in row.records):,.0f}",
                f"${statistics.fmean(prices):.4f}" if prices else "n/a",
                "–" if tokens is None else f"{tokens:,.0f}",
                "–" if p50 is None else f"{p50 / 1000:.2f} s / {p95 / 1000:.2f} s",
            ]
        )
    headers = [
        "",
        "Context tokens",
        "Answer cost (list price)",
        "Rerank tokens per question",
        "Rerank latency p50 / p95",
    ]
    return [
        "## What a question costs",
        "Means over the questions. The rerank latency is that of the one extra request, measured "
        "from the machine that ran the evaluation.",
        table(headers, body),
    ]


def render_heldout(rows: Sequence[Measured], commentary: str | None = None) -> str:
    """The report of the four configurations, in the order of `HELDOUT_CONFIGS`."""
    if [row.config.key for row in rows] != [config.key for config in HELDOUT_CONFIGS]:
        raise ValueError("the held-out report needs all four configurations in their order")
    first = rows[0].run
    assert first.answers is not None
    answers = first.answers
    decision = decide({row.config.key: scores_of(row.run, "correctness") for row in rows})
    by_key = {row.config.key: row for row in rows}
    parts = [
        "# Held-out evaluation",
        f"{first.golden_questions} questions that no setting was chosen on "
        "([eval/heldout.jsonl](../eval/heldout.jsonl)), asked of four settings of the pipeline: "
        f"answers by `{answers.model}`, scored {answers.repeats} times each by the judge "
        f"(`{', '.join(answers.judges)}`), a context packed within "
        f"{answers.settings['context_budget']} tokens. Made by `rag heldout`; the runs are in "
        "[eval/heldout/](eval/heldout/).",
        f"- Repository: `{first.repository}`\n- Held-out set: sha256 `{first.golden_sha256[:16]}`",
        "## The rule, written before the measurement",
        RULE,
        "## Results",
        summary_table(rows),
        *_differences(by_key),
        *_decision_text(decision),
        *correctness_by_type(rows),
        *_flow(rows),
        *other_measures(rows),
        *_costs(rows),
    ]
    if commentary and commentary.strip():
        parts.append(commentary.strip())
    return "\n\n".join(parts) + "\n"
