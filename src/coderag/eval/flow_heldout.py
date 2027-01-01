"""Stage 2 of sprint 32: the cross-stack held-out set, measured once.

The arms and the rules are in eval/README.md ("The cross-stack evaluation (sprint 32)"), committed
before stage 1. One command makes every record, in this order: the contexts (no model), one answer
from `names` and one from `chain`, the frozen tracer with and without adapters, the judgements.

    python -m coderag.eval.flow_heldout --owner-agreed --max-usd 0.87

The system that is measured is written down first (`system.json`): the commit, the source and the
questions. A run that broke off goes on from its records with exactly that system and no other; a
finished one is refused. Nothing is printed about the results.

`--rehearse o10` does the same with seen golden questions, into a folder of its own, with what is
left of the money of stage 1.
"""

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.context.docs import joined
from coderag.eval.answer_notes import AnswerNote, load_notes
from coderag.eval.cross_stack import (
    GOLDEN_NOTES,
    HELDOUT,
    HELDOUT_NOTES,
    CrossQuestion,
    load_cross,
)
from coderag.eval.cross_stack_run import ContextRecord, Searched, _arm, blocks_of, save, searched
from coderag.eval.flow_run import RUNS, allowed, load_split, run_judge, run_single, run_trace
from coderag.eval.tracer_run import VOYAGE_TOKENS, chosen, load, with_links
from coderag.generate.base import GenerationError
from coderag.generate.ledger import Ledger
from coderag.tracer.prompt import TRACER_VERSION

STAGE_2_USD = 0.87  # the share of this stage, whatever stage 1 left
SYSTEM = "system.json"
JUDGEMENTS = "judgements.json"
CONTEXTS = "contexts.json"
CONTEXT_ARMS = ("names", "chain", "walk", "sections")  # the last two inform only
ANSWER_ARMS = ("single-names", "single-chain", "tracer", "tracer-bare")
REHEARSAL = Path("data/out/flow-rehearsal")
MEASURED = ("src", "eval", "pyproject.toml", "uv.lock")  # what makes the system and the questions


class Refused(RuntimeError):
    """The measurement may not start."""


# --- the system that is measured -----------------------------------------------------------------


def git(*words: str) -> str:
    made = subprocess.run(["git", *words], capture_output=True, text=True, check=True)
    return made.stdout.strip()


@dataclass(frozen=True, slots=True)
class System:
    commit: str
    trees: dict[str, str]  # the hash of everything that is measured
    tracer: str
    model: str
    began: str


def system_now(now: datetime) -> System:
    """What is committed. Anything that is not would be measured and could not be seen later."""
    changed = git("status", "--porcelain", "--", *MEASURED)
    if changed:
        raise Refused(f"not committed:\n{changed}")
    return System(
        git("rev-parse", "HEAD"),
        {name: git("rev-parse", f"HEAD:{name}") for name in MEASURED},
        TRACER_VERSION,
        Settings().answer_model,
        now.isoformat(),
    )


def begin(runs: Path, now: datetime) -> System:
    """Write down the system, or take up a measurement that broke off with the same one."""
    path, system = runs / SYSTEM, system_now(now)
    if (runs / JUDGEMENTS).exists():
        raise Refused(f"{runs.as_posix()} is measured; the held-out set is measured once")
    if not path.exists():
        save(path, asdict(system))
        return system
    before = System(**json.loads(path.read_text(encoding="utf-8")))
    if (before.trees, before.tracer, before.model) != (system.trees, system.tracer, system.model):
        raise Refused(f"the measurement began with the commit {before.commit[:7]}; go on with that")
    return before


def left(system: System, max_usd: float, share: float = STAGE_2_USD) -> float:
    """What this stage may still pay: counted from its beginning, over all its runs."""
    window = (datetime.fromisoformat(system.began), datetime(9999, 1, 1, tzinfo=UTC))
    paid = Ledger.from_settings(Settings()).paid_usd("eval", window)
    return max(0.0, min(max_usd, share - paid))


# --- the contexts --------------------------------------------------------------------------------


def context_record(question: CrossQuestion, one: Searched) -> ContextRecord:
    """The contexts of a question in every arm that needs no model."""
    vector = one.repo.embedder.embed_query(question.question)
    chain = with_links(one, "chain")
    today = chain.context(question.question, vector).pack
    extra = chain.section_pack(question.question, vector)
    packs = {
        "names": with_links(one, "names").context(question.question, vector).pack,
        "chain": today,
        "walk": replace(chain, asks_at_forks=False).context(question.question, vector).pack,
        "sections": joined(today, extra, today.budget + extra.budget),
    }
    arms = {name: _arm(question, blocks_of(pack), pack.tokens) for name, pack in packs.items()}
    return ContextRecord(question.id, question.repo, question.flow.value, arms)


def run_contexts(questions: Sequence[CrossQuestion], path: Path) -> float:
    with searched() as repos:
        made = [context_record(question, repos[question.repo]) for question in questions]
    save(path, [asdict(one) for one in made])
    return 0.0


# --- the measurement -----------------------------------------------------------------------------


def embedded(runs: Path) -> int:
    """The tokens that the searches of the recorded traces were embedded with."""
    paths = [runs / f"{arm}.json" for arm in ("tracer", "tracer-bare")]
    return sum(one["embedded_tokens"] for path in paths if path.exists() for one in load(path))


def measure(
    questions: Sequence[CrossQuestion],
    notes: dict[str, AnswerNote],
    runs: Path,
    most: Callable[[], float],
    voyage_tokens: int = VOYAGE_TOKENS,
) -> float:
    """Every record that is not there yet, in the order of the rule."""

    def path(name: str) -> Path:
        return runs / f"{name}.json"

    def searches() -> int:
        return voyage_tokens - embedded(runs)

    steps: list[tuple[str, Callable[[], float]]] = [
        ("contexts", lambda: run_contexts(questions, path("contexts"))),
        *(
            (
                f"single-{links}",
                lambda links=links: run_single(  # type: ignore[misc]
                    questions, path(f"single-{links}"), most(), links
                ),
            )
            for links in ("names", "chain")
        ),
        (
            "tracer",
            lambda: run_trace(questions, path("tracer"), most(), "chain", voyage_tokens=searches()),
        ),
        (
            "tracer-bare",
            lambda: run_trace(
                questions, path("tracer-bare"), most(), "names", False, voyage_tokens=searches()
            ),
        ),
        (
            "judgements",
            lambda: run_judge(
                questions,
                notes,
                {arm: path(arm) for arm in ANSWER_ARMS},
                path("judgements"),
                most(),
            ),
        ),
    ]
    paid = 0.0
    for name, work in steps:
        if path(name).exists():
            print(f"{name}: recorded", file=sys.stderr)
            continue
        print(name, file=sys.stderr, flush=True)
        paid += work()
    return paid


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.flow_heldout")
    parser.add_argument("--max-usd", type=float, required=True, help="no call may pass this")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--owner-agreed", action="store_true", help="the owner approved stage 2")
    which.add_argument("--rehearse", nargs="+", metavar="ID", help="seen golden questions instead")
    parser.add_argument("--runs", type=Path, help="where the records go")
    given: Any = parser.parse_args(argv)
    try:
        if given.rehearse:
            strange = set(given.rehearse) - set(load_split()["seen"])
            if strange:
                raise Refused(f"not among the seen questions: {' '.join(sorted(strange))}")
            runs = given.runs or REHEARSAL
            model = Settings().answer_model
            paid = measure(
                chosen(given.rehearse),
                load_notes(GOLDEN_NOTES),
                runs,
                lambda: allowed(model, given.max_usd),
            )
        else:
            runs = given.runs or RUNS / "heldout"
            system = begin(runs, datetime.now(UTC))
            paid = measure(
                load_cross(HELDOUT),
                load_notes(HELDOUT_NOTES),
                runs,
                lambda: left(system, given.max_usd),
            )
    except (GenerationError, Refused) as error:
        print(f"{error}", file=sys.stderr)
        return 1
    print(f"{runs.as_posix()}: paid in this run ${paid:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
