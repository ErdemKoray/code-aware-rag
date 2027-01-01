"""The cross-stack evaluation of sprint 32: its arms, its money and its records.

What is compared, on which questions and by which rule is in eval/README.md ("The cross-stack
evaluation (sprint 32)"), committed before. Stage 1 works on the golden set:

    python -m coderag.eval.flow_run single control --max-usd 0.08
    python -m coderag.eval.flow_run trace control --max-usd 0.14

A record is written once. Turns, answers and judgements are kept under everything that led to them,
so a command that broke off goes on where it was and pays nothing twice. The commands print what was
paid and nothing about the results: those of the control questions are not looked at while the
tracer is still being changed.
"""

import argparse
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.eval.cross_stack_run import Searched, blocks_of, paying, save, searched
from coderag.eval.tracer_run import TURNS, chosen, trace_record, traced, with_links
from coderag.generate.answer import AnswerParams, answer_question
from coderag.generate.base import GenerationError
from coderag.generate.cache import AnswerCache
from coderag.generate.claude import AnthropicGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.spend import SpendGuard, Spent
from coderag.tracer.model import ClaudeTurns, PaidTurns, RecordedTurns
from coderag.tracer.prompt import TRACER_VERSION

RUNS = Path("reports/eval/flow")
SPLIT = Path("eval/flow_split.json")
GROUPS = ("tuning", "control")
SINGLE = AnswerParams(max_tokens=8_000, effort="medium")  # the effort of the tracer, never cut
LINKS = ("chain", "names")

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


# --- questions -----------------------------------------------------------------------------------


def load_split(path: Path = SPLIT) -> dict[str, list[str]]:
    return json.loads(path.read_text(encoding="utf-8"))


# --- the arms ------------------------------------------------------------------------------------


@contextmanager
def turns_of(model: str, max_usd: float, start: Spent) -> Iterator[RecordedTurns]:
    """Turns of a model behind the limits of the command, each kept."""
    base = Settings()
    ledger = Ledger.from_settings(base)
    most = may_spend(paid_so_far(ledger), model, max_usd)
    guard = SpendGuard("eval", ledger, start.today_usd + most, start.month_usd + most)
    cache = AnswerCache.open(TURNS)
    try:
        paid = PaidTurns(ClaudeTurns.from_settings(base, model), guard, ledger.log("eval"))
        yield RecordedTurns(cache, model, paid)
    finally:
        cache.close()


def spent_now() -> Spent:
    return SpendGuard("eval", Ledger.from_settings(Settings()), 0.0, 0.0).spent()


def run_trace(ids: Sequence[str], path: Path, max_usd: float) -> float:
    """The tracer on the questions, from the context of today."""
    records, paid = [], 0.0
    with searched() as repos, turns_of(Settings().answer_model, max_usd, spent_now()) as turns:
        for question in chosen(ids):
            made, pack, embedded = traced(
                with_links(repos[question.repo], "chain"), question.question, turns
            )
            paid += made.paid_usd
            records.append(trace_record(question, made, pack, embedded))
            _progress(len(records), len(ids))
    save(path, records)
    return paid


def run_single(ids: Sequence[str], path: Path, max_usd: float, links: str) -> float:
    """One answer for each question, with the effort of the tracer and room to end."""
    base = Settings()
    generator = AnthropicGenerator.from_settings(base, base.answer_model)
    start = spent_now()
    most = may_spend(paid_so_far(Ledger.from_settings(base)), generator.model, max_usd)
    records, paid = [], 0.0
    with searched() as repos:
        for question in chosen(ids):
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
            _progress(len(records), len(ids))
    save(path, records)
    return paid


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
    given: Any = parser.parse_args(argv)
    ids = load_split()[given.group]
    runs: Path = given.runs
    if given.command == "single":
        path = runs / f"{given.group}-single-{given.links}.json"
        return once(path, lambda: run_single(ids, path, given.max_usd, given.links))
    path = runs / f"{given.group}-{TRACER_VERSION}.json"
    return once(path, lambda: run_trace(ids, path, given.max_usd))


if __name__ == "__main__":
    sys.exit(main())
