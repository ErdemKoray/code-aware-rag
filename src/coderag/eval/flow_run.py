"""The cross-stack evaluation of sprint 32: its arms, its money and its records.

What is compared, on which questions and by which rule is in eval/README.md ("The cross-stack
evaluation (sprint 32)"), committed before. Stage 1 works on the golden set:

    python -m coderag.eval.flow_run single control --max-usd 0.08
    python -m coderag.eval.flow_run trace control --max-usd 0.14
    python -m coderag.eval.flow_run tune round-1 --max-usd 0.05      the six tuning questions
    python -m coderag.eval.flow_run retell claude-sonnet-5-6 --first 1 --trial --max-usd 0.10
    python -m coderag.eval.flow_run judge control --max-usd 0.15     every recorded arm, blind
    python -m coderag.eval.flow_run report                           reports/cross-stack.md

A record is written once. Turns, answers and judgements are kept under everything that led to them,
so a command that broke off goes on where it was and pays nothing twice. The commands print what was
paid and nothing about the results: those of the control questions are not looked at while the
tracer is still being changed.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.context.pack import Part
from coderag.eval.answer_notes import AnswerNote, load_notes
from coderag.eval.cross_stack import GOLDEN_NOTES, CrossQuestion
from coderag.eval.cross_stack_run import (
    JUDGE_REPEATS,
    NAMES,
    Searched,
    blocks_of,
    paying,
    save,
    searched,
)
from coderag.eval.judge import JudgeItem, judge_answer
from coderag.eval.retell import retell
from coderag.eval.tracer_run import (
    TURNS,
    VOYAGE_TOKENS,
    chosen,
    judge_context,
    load,
    trace_record,
    traced,
    with_links,
)
from coderag.generate.answer import AnswerParams, answer_question
from coderag.generate.base import GenerationError
from coderag.generate.cache import AnswerCache
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.prompt import STATUS_ANSWERED, STATUS_NOT_FOUND
from coderag.generate.spend import SpendGuard, Spent
from coderag.repos import Registry
from coderag.tracer.chain import Seen
from coderag.tracer.files import RepoFiles
from coderag.tracer.model import ClaudeTurns, PaidTurns, RecordedTurns
from coderag.tracer.prompt import TRACER_VERSION

RUNS = Path("reports/eval/flow")
REPORT = Path("reports/cross-stack.md")
SPLIT = Path("eval/flow_split.json")
GROUPS = ("tuning", "control")
SINGLE = AnswerParams(max_tokens=8_000, effort="medium")  # the effort of the tracer, never cut
LINKS = ("chain", "names")
ROUNDS = ("round-1", "round-2")
RETOLD = {"claude-sonnet-5-6": "retold-sonnet", "claude-haiku-5-5": "retold-haiku"}
ARMS = ("single-chain", "t2", "t3", *RETOLD.values())  # of the control questions
LINE_CHARS = 400  # a longer line was shown to the tracer cut

# --- money ---------------------------------------------------------------------------------------

SINCE = datetime(2027, 1, 1, 20, 0, tzinfo=UTC)  # after the last call of sprint 31
SONNET = "claude-sonnet-5-6"


@dataclass(frozen=True, slots=True)
class Paid:
    """What this sprint has paid so far."""

    sonnet: float
    rest: float


STAGE_1 = Paid(sonnet=0.50, rest=0.63)  # the most; the other $0.87 belong to stage 2


def paid_so_far(ledger: Ledger) -> Paid:
    window = (SINCE, datetime(9999, 1, 1, tzinfo=UTC))
    sonnet = ledger.paid_usd("eval", window, model=SONNET)
    return Paid(sonnet, ledger.paid_usd("eval", window) - sonnet)


def may_spend(paid: Paid, model: str, max_usd: float, most: Paid = STAGE_1) -> float:
    """What a command may still pay: never more than what is left of its share."""
    left = most.sonnet - paid.sonnet if model == SONNET else most.rest - paid.rest
    return max(0.0, min(max_usd, left))


def allowed(model: str, max_usd: float) -> float:
    return may_spend(paid_so_far(Ledger.from_settings(Settings())), model, max_usd)


# --- questions -----------------------------------------------------------------------------------


def load_split(path: Path = SPLIT) -> dict[str, list[str]]:
    return json.loads(path.read_text(encoding="utf-8"))


# --- the arms ------------------------------------------------------------------------------------


@contextmanager
def turns_of(model: str, most: float, start: Spent) -> Iterator[RecordedTurns]:
    """Turns of a model that cannot cost more than `most`, each kept."""
    base = Settings()
    ledger = Ledger.from_settings(base)
    guard = SpendGuard("eval", ledger, start.today_usd + most, start.month_usd + most)
    cache = AnswerCache.open(TURNS)
    try:
        paid = PaidTurns(ClaudeTurns.from_settings(base, model), guard, ledger.log("eval"))
        yield RecordedTurns(cache, model, paid)
    finally:
        cache.close()


def spent_now() -> Spent:
    return SpendGuard("eval", Ledger.from_settings(Settings()), 0.0, 0.0).spent()


def run_trace(
    questions: Sequence[CrossQuestion],
    path: Path,
    most: float,
    links: str = "chain",
    adapters: bool = True,
    voyage_tokens: int = VOYAGE_TOKENS,
) -> float:
    """The tracer on the questions, from the context with these links."""
    records, paid = [], 0.0
    with searched() as repos, turns_of(Settings().answer_model, most, spent_now()) as turns:
        for question in questions:
            made, pack, embedded = traced(
                with_links(repos[question.repo], links),
                question.question,
                turns,
                adapters,
                voyage_tokens,
            )
            voyage_tokens -= embedded
            paid += made.paid_usd
            records.append(trace_record(question, made, pack, embedded))
            _progress(len(records), len(questions))
    save(path, records)
    return paid


def run_single(questions: Sequence[CrossQuestion], path: Path, most: float, links: str) -> float:
    """One answer for each question, with the effort of the tracer and room to end."""
    base = Settings()
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    start = spent_now()
    records, paid = [], 0.0
    with searched() as repos:
        for question in questions:
            one: Searched = with_links(repos[question.repo], links)
            pack = one.today(question.question)
            with paying(one.repo.settings, base, most, start) as tools:
                answer = answer_question(
                    question.question,
                    pack,
                    generator,
                    params=SINGLE,
                    cache=tools.answer_cache,
                    log=tools.answer_log,
                    guard=tools.guard,
                    keep_cut=True,
                )
            paid += answer.paid_usd
            records.append(
                {
                    "id": question.id,
                    "repo": question.repo,
                    "status": answer.status,
                    "answer": answer.text,
                    "stop_reason": answer.stop_reason,
                    "invalid_citations": len(answer.invalid_citations),
                    "usage": asdict(answer.usage),
                    "cost_usd": answer.cost_usd,
                    "seconds": answer.seconds,
                    "context": blocks_of(pack),
                }
            )
            _progress(len(records), len(questions))
    save(path, records)
    return paid


def files_of(one: Searched) -> RepoFiles:
    """The files of a repository as the tracer may read them."""
    settings = one.repo.settings
    indexed = dict(one.repo.graph.execute("SELECT path, sha256 FROM files").fetchall())
    indexed |= Registry.from_settings(settings).docs_files(settings.repo_id or "")
    return RepoFiles(settings.repo_path, indexed)


def run_retell(model: str, traces: Path, path: Path, most: float, first: int) -> float:
    """The chains of `t3` told again by a model, in the order of the questions."""
    records, paid = [], 0.0
    made = load(traces)[:first]
    with searched() as repos, turns_of(model, most, spent_now()) as turns:
        for question, trace in zip(chosen([one["id"] for one in made]), made, strict=True):
            again = retell(question.question, trace, files_of(repos[question.repo]), turns)
            paid += again.paid_usd
            records.append({"id": question.id, "repo": question.repo, **asdict(again)})
            _progress(len(records), len(made))
    save(path, records)
    return paid


def shown(files: RepoFiles, records: Sequence[dict[str, Any]]) -> list[Part]:
    """Every line that any answer of a question was written from, out of the records: the blocks
    of the contexts whole, what a tool showed as the tool shows it."""
    seen = Seen()
    for record in records:
        for path, start, end in record.get("context", ()):
            seen.add(path, start, files.lines(path)[start - 1 : end])
    for record in records:
        for path, start, end in record.get("seen", ()):
            lines = files.lines(path)[start - 1 : end]
            cut = [x if len(x) <= LINE_CHARS else x[:LINE_CHARS] + " ..." for x in lines]
            seen.add(path, start, cut)
    return seen.parts()


def run_judge(
    questions: Sequence[CrossQuestion],
    notes: Mapping[str, AnswerNote],
    arms: Mapping[str, Path],
    path: Path,
    most: float,
) -> float:
    """Every answer of a question against the same points and the same context. The judge is not
    told which arm it reads, nor that there are others."""
    base = Settings()
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    start = spent_now()
    made = {arm: {one["id"]: one for one in load(file)} for arm, file in arms.items()}
    records: list[dict[str, Any]] = []
    paid = 0.0
    with searched() as repos:
        for number, question in enumerate(questions, start=1):
            one = repos[question.repo]
            answers = {arm: of[question.id] for arm, of in made.items() if question.id in of}
            context = judge_context(shown(files_of(one), list(answers.values())))
            with paying(one.repo.settings, base, most, start) as tools:
                for arm, answer in answers.items():
                    item = JudgeItem(
                        question=question.question,
                        points=tuple(point.point for point in notes[question.id].points),
                        context=context,
                        status=status_of(answer),
                        answer=answer["answer"],
                        project=NAMES[question.repo],
                    )
                    for repeat in range(1, JUDGE_REPEATS + 1):
                        verdict = judge_answer(
                            item,
                            generator,
                            cache=tools.judge_cache,
                            log=tools.judge_log,
                            repeat=repeat,
                            guard=tools.guard,
                        )
                        paid += verdict.paid_usd
                        scores = verdict.scores or {}
                        records.append(
                            {
                                "id": question.id,
                                "arm": arm,
                                "repeat": repeat,
                                "scores": {key: asdict(score) for key, score in scores.items()},
                                "cost_usd": verdict.cost_usd,
                            }
                        )
            _progress(number, len(questions))
    save(path, records)
    return paid


def status_of(answer: dict[str, Any]) -> str:
    """What the judge is told of an answer: the same two words for every arm."""
    if "links" in answer:
        return STATUS_ANSWERED if answer["links"] else STATUS_NOT_FOUND
    return answer.get("status", STATUS_ANSWERED)


def _progress(number: int, total: int) -> None:
    print(f"  {number}/{total}", file=sys.stderr, flush=True)


# --- the command line ----------------------------------------------------------------------------


def once(path: Path, work: Callable[[], float]) -> int:
    """Do the work of a record that is not there yet."""
    if path.exists():
        print(f"{path.as_posix()} is recorded; it is not written again", file=sys.stderr)
        return 1
    try:
        paid = work()
    except GenerationError as error:
        print(f"{error}\nWhat was done is kept; run the command again to go on.", file=sys.stderr)
        return 1
    print(f"{path.as_posix()}: paid in this run ${paid:.4f}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.flow_run")
    parser.add_argument("--runs", type=Path, default=RUNS)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("single", "one answer"), ("trace", "the tracer as it is now")):
        one = commands.add_parser(name, help=text)
        one.add_argument("group", choices=GROUPS)
        one.add_argument("--max-usd", type=float, required=True, help="no call may pass this")
    commands.choices["single"].add_argument("--links", choices=LINKS, default="chain")
    tune = commands.add_parser("tune", help="the tracer on the tuning questions")
    tune.add_argument("round", choices=ROUNDS)
    again = commands.add_parser("retell", help="the control chains told again by a model")
    again.add_argument("model", choices=RETOLD)
    again.add_argument("--first", type=int, required=True, help="how many questions")
    again.add_argument("--trial", action="store_true", help="to learn the cost; not the arm")
    judge = commands.add_parser("judge", help="judge every recorded arm of a group")
    judge.add_argument("group", choices=("control",))
    report = commands.add_parser("report", help="write the report from the records")
    report.add_argument("--output", type=Path, default=REPORT)
    for one in (tune, again, judge):
        one.add_argument("--max-usd", type=float, required=True, help="no call may pass this")
    given: Any = parser.parse_args(argv)
    runs: Path = given.runs
    if given.command == "report":
        from coderag.eval.flow_report import write_report

        write_report(runs, given.output)
        print(given.output.as_posix())
        return 0
    haiku = Settings().answer_model
    if given.command == "tune":
        path = runs / f"tuning-{given.round}.json"
        tuned = chosen(load_split()["tuning"])
        return once(path, lambda: run_trace(tuned, path, allowed(haiku, given.max_usd)))
    if given.command == "retell":
        # A first question alone tells the cost; its record is not the one of the arm.
        part = f"-first-{given.first}" if given.trial else ""
        path = runs / f"control-{RETOLD[given.model]}{part}.json"
        traces = runs / "control-t3.json"
        most = allowed(given.model, given.max_usd)
        return once(path, lambda: run_retell(given.model, traces, path, most, given.first))
    if given.command == "judge":
        arms = {arm: runs / f"control-{arm}.json" for arm in ARMS}
        arms = {arm: file for arm, file in arms.items() if file.exists()}
        path = runs / "control-judgements.json"
        notes = load_notes(GOLDEN_NOTES)
        control, most = chosen(load_split()["control"]), allowed(haiku, given.max_usd)
        return once(path, lambda: run_judge(control, notes, arms, path, most))
    questions = chosen(load_split()[given.group])
    if given.command == "single":
        path = runs / f"{given.group}-single-{given.links}.json"
        return once(
            path, lambda: run_single(questions, path, allowed(haiku, given.max_usd), given.links)
        )
    path = runs / f"{given.group}-{TRACER_VERSION}.json"
    return once(path, lambda: run_trace(questions, path, allowed(haiku, given.max_usd)))


if __name__ == "__main__":
    sys.exit(main())
