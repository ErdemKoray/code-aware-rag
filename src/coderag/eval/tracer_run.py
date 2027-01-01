"""The tracer against the single answer (sprint 31): the baseline, the runs and the judgements.

What is measured, on which questions and by which rule is in eval/README.md ("The tracer
(sprint 31)"), committed before. `contexts` builds the contexts of the 45 cross-stack golden
questions again, after the masker changed four chunks: that difference belongs to the masker and is
never counted for the tracer. It needs the cached question vectors only.

    python -m coderag.eval.tracer_run contexts

Records are not written again. The held-out questions are never read here.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import asdict, replace
from pathlib import Path

from coderag.eval.cross_stack import GOLDEN, load_cross
from coderag.eval.cross_stack_report import Records, chains, files_in, load_contexts
from coderag.eval.cross_stack_run import ARMS, Searched, save, searched

RUNS = Path("reports/eval/tracer")
LINKS = ("names", "chain")
BEFORE = {  # the same contexts with the masker of sprint 30
    "names": Path("reports/eval/cross_stack/contexts.json"),
    "chain": Path("reports/eval/chain/round-2.json"),
}


def with_links(one: Searched, links: str) -> Searched:
    settings = one.repo.settings.model_copy(update={"context_links": links})
    return replace(one, repo=replace(one.repo, settings=settings))


def changed(before: Records, after: Records) -> list[str]:
    """The questions whose context (the first arm) holds other blocks or tokens."""
    return [
        old.id
        for old, new in zip(before, after, strict=True)
        if old.arms[ARMS[0]] != new.arms[ARMS[0]]
    ]


def run_contexts(runs: Path) -> None:
    questions = load_cross(GOLDEN)
    with searched() as repos:
        for links in LINKS:
            made = {key: with_links(one, links) for key, one in repos.items()}
            records = [made[question.repo].measure(question) for question in questions]
            save(runs / f"contexts-{links}.json", [asdict(record) for record in records])


def compare_contexts(runs: Path) -> str:
    """What the masker alone changed."""
    lines = []
    for links in LINKS:
        before, after = load_contexts(BEFORE[links]), load_contexts(runs / f"contexts-{links}.json")
        arm = ARMS[0]
        lines.append(f"{links}: other contexts in {', '.join(changed(before, after)) or 'none'}")
        for name, records in (("before", before), ("after", after)):
            full, connected = chains(records, arm)
            files, lined = files_in(records, arm), files_in(records, arm, by_lines=True)
            lines.append(
                f"  {name}: full chains {full}, connected {connected}, "
                f"files {files[0]}/{files[1]}, by lines {lined[0]}/{lined[1]}"
            )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.tracer_run")
    parser.add_argument("--runs", type=Path, default=RUNS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("contexts", help="build the contexts again with the masker of today")
    given = parser.parse_args(argv)
    if any((given.runs / f"contexts-{links}.json").exists() for links in LINKS):
        print("the contexts are recorded; they are not written again", file=sys.stderr)
        return 1
    run_contexts(given.runs)
    print(compare_contexts(given.runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
