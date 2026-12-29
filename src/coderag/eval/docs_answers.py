"""Whether documentation in the context makes answers better or worse (S23).

Every question of four sets (the FastAPI golden set, click, the held-out set and the documentation
set) is answered and judged twice over: with the context of today ("off") and with documentation on
top of it ("extra"). The rule that reads the result, `decide`, is in eval/README.md and was
committed before the first answer. Answers and judgements go through the caches of `rag eval`, and
`--max-usd` is a ceiling no call may pass.

    python -m coderag.eval.docs_answers run --max-usd 0.60
"""

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from coderag.config import Settings
from coderag.eval.answer_notes import AnswerNote, load_notes
from coderag.eval.answers import (
    AnswerRecord,
    AnswerSection,
    JudgeSpec,
    Tools,
    evaluate_answers,
    section_to_data,
)
from coderag.eval.docs_context import CODE_SETS, DOCS_SET, HELDOUT, REPOS, Opened, opened
from coderag.eval.docs_golden import DocQuestion, load_docs_golden
from coderag.eval.golden import LineRange, load_golden
from coderag.eval.markdown import table
from coderag.eval.stats import mean, paired_difference
from coderag.generate.answer import AnswerParams
from coderag.generate.base import GenerationError, Generator
from coderag.generate.cache import AnswerCache
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.spend import SpendGuard, Spent, eval_guard

ARMS = ("off", "extra")
JUDGE_REPEATS = 2
NOTES = {
    "golden": Path("eval/answer_notes.jsonl"),
    "click": Path("eval/click_notes.jsonl"),
    "heldout": Path("eval/heldout_notes.jsonl"),
    "docs": Path("eval/docs_notes.jsonl"),
}
SETS = {
    "golden": "FastAPI golden",
    "click": "click",
    "heldout": "held-out",
    "docs": "documentation",
}
CODE = ("golden", "click", "heldout")

# The rule of eval/README.md.
MEAN_DROP = {"golden": 0.10, "click": 0.20, "heldout": 0.10}
BIG_DROP = 2.0  # a drop of a code question by this much or more is a large one
BIG_DROPS = 3  # at most this many large drops, the three code sets together
DOCS_GAIN = 0.50
UNSCORED = 2  # per set; with more, the rule does not hold
_EPSILON = 1e-9  # scores are halves; their means are not exact floats

# Per set, per question: its correctness without and with documentation (None: not judged).
Scores = Mapping[str, Mapping[str, tuple[float | None, float | None]]]


class DocType(StrEnum):
    INSTALL = "install"
    ARCHITECTURE = "architecture"


@dataclass(frozen=True, slots=True)
class Asked:
    """A documentation question in the form `evaluate_answers` takes."""

    id: str
    question: str
    type: DocType
    expected_files: tuple[str, ...]
    expected_symbols: tuple[str, ...] = ()
    expected_lines: tuple[LineRange, ...] = ()


def asked(question: DocQuestion) -> Asked:
    return Asked(question.id, question.question, DocType(question.type), question.expected_files)


# --- the rule ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    passed: bool
    detail: str


def both(scores: Mapping[str, tuple[float | None, float | None]]) -> dict[str, float]:
    """The difference (extra - off) of every question that was judged in both arms."""
    return {
        name: extra - off
        for name, (off, extra) in scores.items()
        if off is not None and extra is not None
    }


def decide(scores: Scores) -> list[Check]:
    """The checks of the rule; `extra` becomes the default only when every one passes."""
    checks = []
    for name in (*CODE, "docs"):
        found = scores[name]
        differences = both(found)
        unscored = sorted(set(found) - set(differences))
        if unscored:
            checks.append(
                Check(
                    f"{SETS[name]}: questions judged",
                    len(unscored) <= UNSCORED,
                    f"left out: {', '.join(unscored)}",
                )
            )
        change = mean(list(differences.values()))
        needed = DOCS_GAIN if name == "docs" else -MEAN_DROP[name]
        checks.append(
            Check(
                f"{SETS[name]}: mean difference",
                change is not None and change >= needed - _EPSILON,
                "not measured" if change is None else f"{change:+.3f}, needed {needed:+.2f}",
            )
        )
    dropped = [
        f"{question} ({difference:+.1f})"
        for name in CODE
        for question, difference in both(scores[name]).items()
        if difference <= -BIG_DROP + _EPSILON
    ]
    checks.append(
        Check(
            f"code questions: at most {BIG_DROPS} drop by {BIG_DROP:g} points or more",
            len(dropped) <= BIG_DROPS,
            f"{len(dropped)}: {', '.join(dropped)}" if dropped else "0",
        )
    )
    return checks


# --- the report --------------------------------------------------------------------------------

Records = Mapping[str, Mapping[str, Sequence[AnswerRecord]]]  # set -> arm -> records


def scores_of(records: Records) -> Scores:
    made = {}
    for name, arms in records.items():
        off = {r.id: r.mean_score("correctness") for r in arms["off"]}
        extra = {r.id: r.mean_score("correctness") for r in arms["extra"]}
        made[name] = {question: (off[question], extra[question]) for question in off}
    return made


def _number(value: float | None, form: str = ".2f") -> str:
    return "n/a" if value is None else format(value, form)


def _means(records: Records) -> str:
    rows = []
    for name, found in scores_of(records).items():
        differences = list(both(found).values())
        pairs = [v for v in found.values() if None not in v]
        interval = paired_difference([v[0] for v in pairs], [v[1] for v in pairs])
        rows.append(
            [
                SETS[name],
                str(len(found)),
                _number(mean([v[0] for v in pairs])),
                _number(mean([v[1] for v in pairs])),
                _number(mean(differences), "+.3f"),
                "n/a" if interval is None else f"{interval.low:+.2f} to {interval.high:+.2f}",
                str(sum(d > 0 for d in differences)),
                str(sum(d < 0 for d in differences)),
            ]
        )
    headers = ["Set", "Questions", "off", "extra", "Difference", "95% interval", "Up", "Down"]
    return table(headers, rows)


def _changed(records: Records) -> str:
    rows = [
        [SETS[name], question, f"{off:.1f}", f"{extra:.1f}"]
        for name, found in scores_of(records).items()
        for question, (off, extra) in found.items()
        if off is not None and extra is not None and abs(extra - off) >= 1 - _EPSILON
    ]
    return table(["Set", "Question", "off", "extra"], rows, left=(0, 1)) if rows else "None."


def _mean_score(records: Sequence[AnswerRecord], criterion: str) -> str:
    values = [record.mean_score(criterion) for record in records]
    return _number(mean([value for value in values if value is not None]))


def _other(records: Records) -> str:
    rows = []
    for name, arms in records.items():
        for arm in ARMS:
            found = arms[arm]
            prices = [r.cost_usd for r in found if r.cost_usd is not None]
            rows.append(
                [
                    SETS[name],
                    arm,
                    _mean_score(found, "groundedness"),
                    _mean_score(found, "citations"),
                    str(sum(r.invalid_citations for r in found)),
                    str(sum(r.status == "NOT_FOUND" for r in found)),
                    f"{mean([float(r.context_tokens) for r in found]) or 0:,.0f}",
                    f"${mean(prices) or 0:.4f}",
                ]
            )
    headers = [
        "Set",
        "Arm",
        "Groundedness",
        "Citations",
        "Invalid citations",
        "Not found",
        "Context tokens",
        "Answer cost (list price)",
    ]
    return table(headers, rows, left=(0, 1))


def render(records: Records, model: str, paid_usd: float) -> str:
    checks = decide(scores_of(records))
    holds = all(check.passed for check in checks)
    verdict = (
        "**The rule holds: `extra` becomes the default.**"
        if holds
        else "**The rule does not hold: the default stays `off`.**"
    )
    parts = [
        "# Answers with documentation in the context (sprint 23)",
        "The rule is in [eval/README.md](../eval/README.md), committed before the first answer. "
        f"Answers and judge: `{model}`; every answer is judged {JUDGE_REPEATS} times and a "
        "question's score is the mean of its correctness scores. *off* is the context of today, "
        "*extra* adds documentation on top of it. Made by `python -m coderag.eval.docs_answers`; "
        "the records are in [eval/docs_answers/](eval/docs_answers/). "
        f"Paid in the run that wrote this: ${paid_usd:.4f}.",
        "## Correctness",
        _means(records),
        "## The rule",
        table(
            ["Check", "Result", "Found"],
            [[c.name, "holds" if c.passed else "**fails**", c.detail] for c in checks],
            left=(0, 1, 2),
        ),
        verdict,
        "## Questions whose score moved by a point or more",
        _changed(records),
        "## Reported, not used",
        _other(records),
        "## Limitations",
        "- **The writers of the documentation set and of its key points were not blind to the "
        "project.** The tool they ran in had loaded the project's `CLAUDE.md`, recent commit "
        "titles and messages of the owner into their sessions: for the questions, excerpts with "
        "the plan for the set; for the key points, the message approving this check and asking "
        "for its rule. Neither saw a result, and both say they used none of it; their tool calls "
        "were not read back ([eval/README.md](../eval/README.md)). The gain measured on the "
        "documentation questions is worth less than that of a set written blind.\n"
        "- The judge and the answering model are the same Claude model, and no person scored "
        "anything ([reports/judge-reliability.md](judge-reliability.md)).\n"
        "- One writing of each answer: a difference of a point on one question can be chance.",
    ]
    return "\n\n".join(parts) + "\n"


# --- the run -----------------------------------------------------------------------------------


def limits(spent: Spent, settings: Settings, max_usd: float) -> tuple[float, float]:
    """The daily and monthly limits of the run: the usual ones, and never more than `max_usd`
    above what was spent before it."""
    return (
        min(settings.eval_daily_limit_usd, spent.today_usd + max_usd),
        min(settings.eval_monthly_limit_usd, spent.month_usd + max_usd),
    )


def _questions() -> dict[str, list[tuple[str, list]]]:
    """Per set, the questions of each repository."""
    documentation = load_docs_golden(DOCS_SET)
    return {
        "docs": [(n, [asked(q) for q in documentation if q.repo == n]) for n in REPOS],
        "click": [("click", load_golden(CODE_SETS["click"]))],
        "golden": [("fastapi", load_golden(CODE_SETS["fastapi"]))],
        "heldout": [("fastapi", load_golden(HELDOUT))],
    }


def _answer(
    repo: Opened,
    questions: list,
    notes: dict[str, AnswerNote],
    arm: str,
    generator: Generator,
    ledger: Ledger,
    guard: SpendGuard,
) -> list[AnswerRecord]:
    settings = repo.settings
    answers = AnswerCache.open(settings.answer_cache_path)
    judgements = AnswerCache.open(settings.judge_cache_path)
    tools = Tools(
        answers,
        ledger.log("eval", event="answer"),
        judgements,
        ledger.log("eval", event="judge"),
        guard,
        settings.project_name,
    )

    def progress(number: int, total: int) -> None:
        print(f"  {number}/{total} (eval today ${guard.spent().today_usd:.4f})", file=sys.stderr)

    try:
        return evaluate_answers(
            questions,
            notes,
            lambda question: getattr(repo.packs(question), arm),
            generator,
            AnswerParams(settings.answer_max_tokens, settings.answer_effort),
            [JudgeSpec(generator, JUDGE_REPEATS)],
            tools,
            progress,
        )
    finally:
        answers.close()
        judgements.close()


def run(output: Path, runs: Path, max_usd: float) -> bool:
    """Answer, judge, save the records and write the report; whether the rule holds."""
    base = Settings()
    missing = [path.as_posix() for path in NOTES.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"no key points: {', '.join(missing)}")
    sets = _questions()
    notes = {name: load_notes(path) for name, path in NOTES.items()}
    ledger = Ledger.from_settings(base)
    spent = eval_guard(base).spent()
    guard = SpendGuard("eval", ledger, *limits(spent, base, max_usd))
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    records: dict[str, dict[str, list[AnswerRecord]]] = {}
    with opened(REPOS) as repos:
        for name, by_repo in sets.items():
            records[name] = {}
            for arm in ARMS:
                print(f"{SETS[name]}, {arm}", file=sys.stderr)
                records[name][arm] = [
                    record
                    for repo, questions in by_repo
                    for record in _answer(
                        repos[repo], questions, notes[name], arm, generator, ledger, guard
                    )
                ]
    runs.mkdir(parents=True, exist_ok=True)
    paid = 0.0
    for name, arms in records.items():
        for arm, found in arms.items():
            section = AnswerSection(
                model=generator.model,
                judges=(generator.model,),
                repeats=JUDGE_REPEATS,
                settings={"arm": arm, "context_budget": base.context_token_budget},
                records=tuple(found),
            )
            paid += section.paid_usd
            text = json.dumps(section_to_data(section), ensure_ascii=False, indent=1)
            (runs / f"{name}-{arm}.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(records, generator.model, paid), encoding="utf-8", newline="\n")
    return all(check.passed for check in decide(scores_of(records)))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.docs_answers")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run", help="answer, judge and apply the rule")
    one.add_argument("--max-usd", type=float, required=True, help="no call may pass this")
    one.add_argument("-o", "--output", type=Path, default=Path("reports/docs_answers.md"))
    one.add_argument("--runs", type=Path, default=Path("reports/eval/docs_answers"))
    arguments = parser.parse_args(argv)
    try:
        holds = run(arguments.output, arguments.runs, arguments.max_usd)
    except GenerationError as error:
        print(f"{error}\nWhat was done is cached; run the command again to go on.", file=sys.stderr)
        return 1
    print(f"The rule {'holds' if holds else 'does not hold'}. Wrote {arguments.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
