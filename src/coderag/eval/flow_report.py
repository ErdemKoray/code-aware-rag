"""reports/cross-stack.md: the cross-stack evaluation of sprint 32, from the records alone.

The tables and the outcome of every rule are computed here; the text around them is in
eval/flow_commentary.md, and the cause of every low answer, found by reading, in
eval/flow_low.json.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from math import sqrt
from pathlib import Path
from statistics import median, stdev
from typing import Any

from coderag.eval.chain_context import sign_test
from coderag.eval.cross_stack import HELDOUT, REPOS, CrossQuestion, Layer, load_cross
from coderag.eval.cross_stack_report import load_contexts
from coderag.eval.cross_stack_run import ARMS as CONTEXT_ARMS
from coderag.eval.cross_stack_run import NAMES, ContextRecord, full_chain, look
from coderag.eval.markdown import table
from coderag.eval.stats import mean, paired_difference
from coderag.eval.tracer_report import CRITERIA, Side, cited, files_of, kind_of
from coderag.eval.tracer_run import chosen

LOW = 2.0  # correctness at or under this is a low answer
COMMENTARY = Path("eval/flow_commentary.md")
LOW_CAUSES = Path("eval/flow_low.json")
CONTEXTS = Path("reports/eval/tracer/contexts-chain.json")
TITLES = {
    "single-chain": "Single answer",
    "t2": "Tracer `t2`",
    "t3": "Tracer `t3`",
    "retold-sonnet": "`t3` told by Sonnet",
    "retold-haiku": "`t3` told by Haiku",
}
STAGE_2_ARMS = ("single-names", "single-chain", "tracer", "tracer-bare")
TITLES_2 = {
    "single-names": "Single, `names`",
    "single-chain": "Single, `chain`",
    "tracer": "Tracer",
    "tracer-bare": "Tracer without adapters",
}
Sides = dict[str, dict[str, Side]]  # by arm, then by question
Questions = Sequence[CrossQuestion]
ALL = TITLES | TITLES_2


def _load(path: Path) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def _blocks(data: Sequence[Sequence[Any]]) -> tuple[tuple[str, int, int], ...]:
    return tuple((path, start, end) for path, start, end in data)


@dataclass(frozen=True, slots=True)
class Judged:
    """The judgements of one answer: the mean of each score, and the reasons for correctness."""

    scores: dict[str, float | None]
    reasons: tuple[str, ...]


def judged(path: Path) -> dict[tuple[str, str], Judged]:
    found: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for one in _load(path):
        found.setdefault((one["arm"], one["id"]), []).append(one["scores"])
    return {
        key: Judged(
            {name: mean([s[name]["score"] for s in scores if name in s]) for name in CRITERIA},
            tuple(s["correctness"]["reason"] for s in scores if "correctness" in s),
        )
        for key, scores in found.items()
    }


def _single(question: Any, one: Mapping[str, Any], scores: dict[str, float | None]) -> Side:
    context = _blocks(one["context"])
    quoted = tuple(cited(one["answer"], context))
    return Side(
        one["status"],
        look(question.required, context),
        look(question.required, quoted),
        quoted,
        len(one["answer"].split()),
        one["usage"]["output_tokens"],
        1,
        one["cost_usd"],
        one["seconds"],
        scores,
        one["stop_reason"] == "max_tokens",
    )


def _traced(question: Any, one: Mapping[str, Any], scores: dict[str, float | None]) -> Side:
    links = tuple((x["path"], x["start_line"], x["end_line"]) for x in one["links"])
    return Side(
        one["status"],
        look(question.required, _blocks(one["seen"])),
        look(question.required, links),
        links,
        len(one["answer"].split()),
        sum(step["usage"]["output_tokens"] for step in one["steps"]),
        len(one["steps"]),
        one["cost_usd"],
        one["seconds"],
        scores,
        one["ending"] != "finished",
    )


def sides_of(
    runs: Path,
    arms: Sequence[str],
    questions: Questions | None = None,
    prefix: str = "control-",
    tracer: str = "t3",
) -> Sides:
    """The answers of every arm that has a record, as what the tables need. Without questions:
    those of the golden set that the records name."""
    verdicts = judged(runs / f"{prefix}judgements.json")
    made: Sides = {}
    for arm in arms:
        path = runs / f"{prefix}{arm}.json"
        if not path.exists():
            continue
        records = {one["id"]: one for one in _load(path)}
        made[arm] = {}
        for question in questions if questions is not None else chosen(list(records)):
            one = records[question.id]
            scores = verdicts[arm, question.id].scores
            if "steps" in one:
                side = _traced(question, one, scores)
            elif "context" in one:
                side = _single(question, one, scores)
            else:  # told again: the chain of the tracer, at the cost of both
                found = made[tracer][question.id]
                side = replace(
                    found,
                    words=len(one["answer"].split()),
                    tokens=found.tokens + one["usage"]["output_tokens"],
                    requests=found.requests + 1,
                    cost_usd=found.cost_usd + one["cost_usd"],
                    seconds=found.seconds + one["seconds"],
                    scores=scores,
                )
            made[arm][question.id] = side
    return made


# --- statistics ----------------------------------------------------------------------------------


def gained_lost(before: Mapping[str, bool], after: Mapping[str, bool]) -> tuple[int, int]:
    both = before.keys() & after.keys()
    return (
        sum(after[one] and not before[one] for one in both),
        sum(before[one] and not after[one] for one in both),
    )


def scores_of(sides: Mapping[str, Side], name: str = "correctness") -> dict[str, float]:
    return {key: one.scores[name] for key, one in sides.items() if one.scores[name] is not None}  # type: ignore[misc]


def chains_cited(sides: Mapping[str, Side], by_lines: bool = True) -> dict[str, bool]:
    return {key: full_chain(one.cited, by_lines) for key, one in sides.items()}


def error_of_mean(values: Sequence[float], questions: int) -> float:
    """The standard error of a mean over so many questions with the spread of these."""
    return stdev(values) / sqrt(questions)


# --- tables --------------------------------------------------------------------------------------


def _number(value: float | None, digits: int) -> str:
    return "–" if value is None else f"{value:,.{digits}f}"


def _mean(sides: Mapping[str, Side], read: Callable[[Side], float | None], digits: int) -> str:
    values = [value for one in sides.values() if (value := read(one)) is not None]
    return _number(mean(values), digits)


def _files(sides: Mapping[str, Side], what: str, by_lines: bool) -> str:
    found = [files_of(getattr(one, what), by_lines) for one in sides.values()]
    return f"{sum(a for a, _ in found)}/{sum(b for _, b in found)}"


def arms_table(made: Sides, names: Mapping[str, str] = TITLES) -> str:
    """Every measure, one column for each arm."""
    lines: list[list[str]] = []

    def row(name: str, of: Callable[[dict[str, Side]], str]) -> None:
        lines.append([name, *(of(sides) for sides in made.values())])

    for what in ("reached", "cited"):
        for by_lines, how in ((False, "by file"), (True, "by lines")):
            row(
                f"Required files {what}, {how}",
                lambda s, w=what, b=by_lines: _files(s, w, b),  # type: ignore[misc]
            )
            row(
                f"Full chain {what}, {how}",
                lambda s, w=what, b=by_lines: (  # type: ignore[misc]
                    f"{sum(full_chain(getattr(x, w), b) for x in s.values())}/{len(s)}"
                ),
            )
    for name in CRITERIA:
        row(f"{name.capitalize()} (1–5)", lambda s, n=name: _mean(s, lambda x: x.scores[n], 2))  # type: ignore[misc]
    row(
        f"Answers with a correctness of {LOW:.0f} or less",
        lambda s: f"{sum(v <= LOW for v in scores_of(s).values())}/{len(s)}",
    )
    row("Words of the answer", lambda s: _mean(s, lambda x: x.words, 0))
    row("Requests to the model", lambda s: _mean(s, lambda x: x.requests, 1))
    row("Cost of a question, $", lambda s: _mean(s, lambda x: x.cost_usd, 4))
    row("Seconds, mean", lambda s: _mean(s, lambda x: x.seconds, 1))
    row("Seconds, median", lambda s: _number(median(x.seconds for x in s.values()), 1))
    row("Cut or ended early", lambda s: str(sum(x.cut for x in s.values())))
    return table(["Measure", *(names.get(arm, arm) for arm in made)], lines)


def repositories_table(made: Sides, questions: Questions, names: Mapping[str, str] = TITLES) -> str:
    lines = []
    for repo in REPOS:
        for arm, sides in made.items():
            own = {q.id: sides[q.id] for q in questions if q.repo == repo and q.id in sides}
            if not own:
                continue
            lines.append(
                [
                    NAMES[repo],
                    names.get(arm, arm),
                    f"{sum(chains_cited(own).values())}/{len(own)}",
                    _files(own, "cited", True),
                    _mean(own, lambda x: x.scores["correctness"], 2),
                    _mean(own, lambda x: x.cost_usd, 4),
                    _mean(own, lambda x: x.seconds, 1),
                ]
            )
    headers = [
        "Repository",
        "Arm",
        "Full chain cited, by lines",
        "Required files cited, by lines",
        "Correctness",
        "Cost, $",
        "Seconds",
    ]
    return table(headers, lines)


def layers_table(made: Sides, names: Mapping[str, str] = TITLES) -> str:
    """Required places cited, by lines; a file that plays two parts counts in both."""
    lines = []
    for arm, sides in made.items():
        cells = []
        for layer in Layer:
            places = [x for one in sides.values() for x in one.cited if x.layer == layer.value]
            cells.append(f"{sum(x.in_lines for x in places)}/{len(places)}")
        lines.append([names.get(arm, arm), *cells])
    return table(["Arm", *(layer.value for layer in Layer)], lines)


def questions_table(made: Sides, names: Mapping[str, str] = TITLES) -> str:
    """Correctness and the cited chain of every question in every arm."""
    ids = list(next(iter(made.values())))
    lines = []
    for one in ids:
        cells = []
        for sides in made.values():
            side = sides.get(one)
            if side is None:
                cells.append("–")
                continue
            mark = (
                "full"
                if full_chain(side.cited, True)
                else "{}/{}".format(*files_of(side.cited, True))
            )
            cells.append(f"{_number(side.scores['correctness'], 1)}, {mark}")
        lines.append([one, *cells])
    return table(["Question", *(names.get(arm, arm) for arm in made)], lines)


def compared(before: Mapping[str, Side], after: Mapping[str, Side]) -> str:
    """The paired difference of two arms, over the questions that both have."""
    ids = [one for one in before if one in after]
    a, b = scores_of(before), scores_of(after)
    ids = [one for one in ids if one in a and one in b]
    found = paired_difference([a[one] for one in ids], [b[one] for one in ids])
    gained, lost = gained_lost(
        {one: chains_cited(before)[one] for one in ids},
        {one: chains_cited(after)[one] for one in ids},
    )
    return (
        f"correctness {found.mean:+.2f} (95% interval {found.low:+.2f} to {found.high:+.2f}; "
        f"better on {found.better}, worse on {found.worse} of {found.pairs}); cited full "
        f"chains, by lines: {gained} gained, {lost} lost"
    )


def wrongly_complete(sides: Mapping[str, Side]) -> tuple[list[str], int]:
    """Chains called complete in which a required file is cited nowhere, and all called so."""
    said = [key for key, one in sides.items() if one.status == "complete"]
    return [key for key in said if not full_chain(sides[key].cited)], len(said)


def low_table(
    made: Sides, causes: Mapping[str, Mapping[str, Any]], names: Mapping[str, str] = TITLES
) -> str:
    """Every answer with a low correctness and its cause; one without a cause says so."""
    lines = []
    for arm, sides in made.items():
        for key, score in scores_of(sides).items():
            if score <= LOW:
                found = causes.get(f"{arm}/{key}", {})
                lines.append(
                    [
                        key,
                        names.get(arm, arm),
                        f"{score:.1f}",
                        found.get("cause", "**not classified**"),
                        found.get("why", ""),
                    ]
                )
    if not lines:
        return "No answer has a correctness of 2 or less."
    return table(["Question", "Arm", "Correctness", "Cause", "What happened"], lines)


def links_outside(sides: Mapping[str, Side], questions: Questions) -> tuple[int, int, int]:
    """Links in a required, in a helpful, and in no labelled file."""
    kinds = [
        kind_of(question, path) for question in questions for path, _, _ in sides[question.id].links
    ]
    return kinds.count("required"), kinds.count("helpful"), kinds.count("outside")


# --- sections ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SectionsResult:
    gained: tuple[str, ...]
    lost: tuple[str, ...]
    files: tuple[int, int]  # before, after
    tokens: tuple[float, float]

    @property
    def passes(self) -> bool:
        return len(self.gained) >= 2 and not self.lost


def sections(path: Path = CONTEXTS) -> SectionsResult:
    """`sections on top` against today's context: the rule of sprint 32."""
    records = load_contexts(path)
    today, on_top = CONTEXT_ARMS[0], CONTEXT_ARMS[1]
    full = {
        arm: {one.id: full_chain(one.arms[arm].required) for one in records}
        for arm in (today, on_top)
    }

    def files(arm: str) -> int:
        return sum(files_of(one.arms[arm].required)[0] for one in records)

    def tokens(arm: str) -> float:
        return sum(one.arms[arm].tokens for one in records) / len(records)

    return SectionsResult(
        tuple(key for key in full[today] if full[on_top][key] and not full[today][key]),
        tuple(key for key in full[today] if full[today][key] and not full[on_top][key]),
        (files(today), files(on_top)),
        (tokens(today), tokens(on_top)),
    )


# --- rules of stage 1 ----------------------------------------------------------------------------


def frozen(made: Sides) -> tuple[str, str]:
    """Which tracer the rule freezes, and why."""
    old, new = made["t2"], made["t3"]
    chains = sum(chains_cited(new).values()) - sum(chains_cited(old).values())
    before, after = mean(list(scores_of(old).values())), mean(list(scores_of(new).values()))
    assert before is not None and after is not None
    worse = chains < -1 or after - before < -0.25
    return ("t2" if worse else "t3"), (
        f"cited full chains {chains:+d} (at least −1), correctness {after - before:+.2f} "
        "(at least −0.25)"
    )


# --- the report ----------------------------------------------------------------------------------

STAGE_1_ARMS = tuple(TITLES)
HELD_OUT = 24


def _means(made: Sides, names: Mapping[str, str] = TITLES) -> str:
    """The spread of the correctness of every arm, and the error it means for 24 questions."""
    lines = []
    for arm, sides in made.items():
        values = list(scores_of(sides).values())
        if len(values) < 2:
            continue
        lines.append(
            [
                names.get(arm, arm),
                str(len(values)),
                _number(mean(values), 2),
                f"{stdev(values):.2f}",
                f"{error_of_mean(values, HELD_OUT):.2f}",
            ]
        )
    headers = ["Arm", "Answers", "Mean", "Standard deviation", "Error of a mean over 24"]
    return table(headers, lines)


def _complete(made: Sides, questions: Questions) -> str:
    lines = []
    for arm in ("t2", "t3", "tracer", "tracer-bare"):
        if arm in made:
            wrong, said = wrongly_complete(made[arm])
            inside = links_outside(made[arm], questions)
            lines.append(
                [
                    ALL[arm],
                    str(said),
                    f"{len(wrong)} ({', '.join(f'`{one}`' for one in wrong)})" if wrong else "0",
                    *map(str, inside),
                ]
            )
    headers = [
        "Arm",
        "Called `complete`",
        "Of these a required file is not cited",
        "Links in a required file",
        "in a helpful one",
        "in none of the labels",
    ]
    return table(headers, lines)


def stage_1(runs: Path, causes: Mapping[str, Mapping[str, Any]], contexts: Path) -> list[str]:
    """What the control questions say, and the rules that were applied to it."""
    made = sides_of(runs, STAGE_1_ARMS)
    questions = chosen(list(made["t3"]))
    version, why = frozen(made)
    context = sections(contexts)
    pairs = [
        (before, after)
        for before, after in (
            ("t2", "t3"),
            ("single-chain", "t3"),
            ("t3", "retold-haiku"),
            ("retold-haiku", "retold-sonnet"),
        )
        if before in made and after in made
    ]
    return [
        "## Stage 1: the 15 control questions",
        arms_table(made),
        "### Pair by pair",
        "\n".join(
            f"- **{TITLES[a]} → {TITLES[b]}**: {compared(made[a], made[b])}." for a, b in pairs
        ),
        "### By repository",
        repositories_table(made, questions),
        "### By layer (required places cited, by lines)",
        layers_table(made),
        "### Question by question (correctness, cited chain by lines)",
        questions_table(made),
        "### Chains called complete, and where the links point",
        _complete(made, questions),
        f"### Answers with a correctness of {LOW:.0f} or less",
        low_table(made, causes),
        "### The error of a mean",
        _means(made),
        "### The rules of stage 1",
        f"- **Frozen tracer:** `{version}`: {why}.\n"
        f"- **Sections (SQL, YAML):** {'go on' if context.passes else 'do not go on'} to the "
        f"held-out set: {len(context.gained)} full chains gained "
        f"({', '.join(f'`{one}`' for one in context.gained) or 'none'}), {len(context.lost)} lost; "
        f"required files {context.files[0]} → {context.files[1]}, tokens of a context "
        f"{context.tokens[0]:,.0f} → {context.tokens[1]:,.0f}.",
    ]


# --- stage 2 -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Check:
    what: str
    found: str
    needed: str
    holds: bool


def _pair(before: Mapping[str, Side], after: Mapping[str, Side]) -> Any:
    a, b = scores_of(before), scores_of(after)
    both = [one for one in a if one in b]
    return paired_difference([a[one] for one in both], [b[one] for one in both])


def _contexts(records: Sequence[ContextRecord], arm: str) -> dict[str, bool]:
    return {one.id: full_chain(one.arms[arm].required) for one in records}


def _context_files(records: Sequence[ContextRecord], arm: str) -> int:
    return sum(files_of(one.arms[arm].required)[0] for one in records)


def decision_1(records: Sequence[ContextRecord], made: Sides) -> tuple[list[Check], Check]:
    """May `chain` stay the default, and may it be called confirmed."""
    gained, lost = gained_lost(_contexts(records, "names"), _contexts(records, "chain"))
    before, after = (_context_files(records, arm) for arm in ("names", "chain"))
    change = _pair(made["single-names"], made["single-chain"]).mean
    p = sign_test(gained, lost)
    return [
        Check(
            "Full chains in the context, by file",
            f"{gained} gained, {lost} lost",
            "+2 or more",
            gained - lost >= 2,
        ),
        Check("Required files in the context", f"{before} → {after}", "not fewer", after >= before),
        Check("Mean correctness", f"{change:+.2f}", "−0.25 or better", change >= -0.25),
    ], Check("Sign test, one-sided", f"p = {p:.4f}", "0.05 or less", p <= 0.05)


def decision_2(made: Sides) -> list[Check]:
    """Is the tracer the default for a question about a flow."""
    single, tracer = made["single-chain"], made["tracer"]
    gained, lost = gained_lost(chains_cited(single), chains_cited(tracer))
    p, change = sign_test(gained, lost), _pair(single, tracer)
    seconds = median(one.seconds for one in tracer.values())
    wrong, said = wrongly_complete(tracer)
    return [
        Check(
            "Cited full chains, by lines",
            f"{gained} gained, {lost} lost, p = {p:.4f}",
            "p of 0.05 or less",
            p <= 0.05,
        ),
        Check(
            "Difference in correctness",
            f"{change.mean:+.2f} ({change.low:+.2f} to {change.high:+.2f})",
            "the interval above 0",
            change.low > 0,
        ),
        Check("Median time", f"{seconds:.1f} s", "25 s or less", seconds <= 25),
        Check(
            "Called `complete` without a required file",
            f"{len(wrong)} of {said}",
            "10% or fewer",
            10 * len(wrong) <= said,
        ),
    ]


def milestone(made: Sides) -> list[Check]:
    """M7: may the phase of the interface start."""
    tracer = made["tracer"]
    full, score = sum(chains_cited(tracer).values()), mean(list(scores_of(tracer).values()))
    assert score is not None
    return [
        Check("Cited full chains, by lines", f"{full} of {len(tracer)}", "14 of 24", full >= 14),
        Check("Mean correctness", f"{score:.2f}", "3.60", score >= 3.60),
    ]


def checks_table(checks: Sequence[Check]) -> str:
    return table(
        ["Measure", "Found", "Needed", "Holds"],
        [[one.what, one.found, one.needed, "yes" if one.holds else "**no**"] for one in checks],
    )


def contexts_table(records: Sequence[ContextRecord]) -> str:
    lines = []
    for arm in records[0].arms:
        full = _contexts(records, arm)
        gained, lost = gained_lost(_contexts(records, "names"), full)
        tokens = sum(one.arms[arm].tokens for one in records) / len(records)
        wanted = sum(files_of(one.arms[arm].required)[1] for one in records)
        lines.append(
            [
                f"`{arm}`",
                f"{sum(full.values())}/{len(full)}",
                f"+{gained} −{lost}",
                f"{_context_files(records, arm)}/{wanted}",
                f"{tokens:,.0f}",
            ]
        )
    headers = ["Context", "Full chains, by file", "Against `names`", "Required files", "Tokens"]
    return table(headers, lines)


def stage_2(runs: Path, questions: Questions, causes: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """What the held-out questions say, and the decisions that were written beforehand."""
    records = load_contexts(runs / "contexts.json")
    made = sides_of(runs, STAGE_2_ARMS, questions, prefix="")
    keep, claim = decision_1(records, made)
    default, passed = decision_2(made), milestone(made)
    pairs = (
        ("single-names", "single-chain"),
        ("single-chain", "tracer"),
        ("tracer-bare", "tracer"),
    )
    return [
        f"## Stage 2: the {len(questions)} held-out questions, measured once",
        "### Decision 1: `chain`",
        checks_table([*keep, claim]),
        f"`chain` {'stays' if all(one.holds for one in keep) else 'does not stay'} the default. "
        + (
            "Confirmed on the held-out set."
            if claim.holds
            else "It could **not** be confirmed on the held-out set."
        ),
        "### Decision 2: the tracer",
        checks_table(default),
        "The tracer is "
        + (
            "the default for questions about a flow."
            if all(one.holds for one in default)
            else "a mode the user chooses."
        ),
        "### Decision 3: milestone M7",
        checks_table(passed),
        f"M7 is {'reached' if all(one.holds for one in passed) else '**not** reached'}.",
        "### The arms",
        arms_table(made, TITLES_2),
        "### Pair by pair",
        "\n".join(
            f"- **{TITLES_2[a]} → {TITLES_2[b]}**: {compared(made[a], made[b])}." for a, b in pairs
        ),
        "### What reaches the context, without a model",
        contexts_table(records),
        "### By repository",
        repositories_table(made, questions, TITLES_2),
        "### By layer (required places cited, by lines)",
        layers_table(made, TITLES_2),
        "### Question by question (correctness, cited chain by lines)",
        questions_table(made, TITLES_2),
        "### Chains called complete, and where the links point",
        _complete(made, questions),
        f"### Answers with a correctness of {LOW:.0f} or less",
        low_table(made, causes, TITLES_2),
        "### The error of a mean",
        _means(made, TITLES_2),
    ]


def write_report(
    runs: Path,
    output: Path,
    commentary: Path = COMMENTARY,
    causes: Path = LOW_CAUSES,
    contexts: Path = CONTEXTS,
) -> None:
    found = json.loads(causes.read_text(encoding="utf-8")) if causes.is_file() else {}
    parts = [
        "# The cross-stack evaluation (sprint 32)",
        "Written by `python -m coderag.eval.flow_run report` from the records in "
        "`reports/eval/flow/`. What is compared and by which rule was committed before the "
        'measurement ([eval/README.md](../eval/README.md), "The cross-stack evaluation '
        '(sprint 32)").',
        commentary.read_text(encoding="utf-8").strip() if commentary.is_file() else "",
        *(
            stage_2(runs / "heldout", load_cross(HELDOUT), found.get("heldout", {}))
            if (runs / "heldout" / "judgements.json").exists()
            else ()
        ),
        *stage_1(runs, found.get("control", {}), contexts),
    ]
    text = "\n\n".join(part for part in parts if part) + "\n"
    output.write_text(text, encoding="utf-8", newline="\n")
