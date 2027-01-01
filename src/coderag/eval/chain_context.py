"""May the chain of a question enter its context? The measurement of sprint 30.

The rule is in eval/README.md ("Stage 2: may the chain enter the context?"), committed before. The
contexts of the 45 cross-stack golden questions are built with CONTEXT_LINKS=names and with `chain`;
the question vectors come from the cache and no model is asked. At most three rounds are measured.
The control, the same walk without a look at the question, is measured once and cannot be chosen.
A later round takes the place of an earlier one that passed only when it passes too.

    python -m coderag.eval.chain_context run round-1
    python -m coderag.eval.chain_context run control
    python -m coderag.eval.chain_context report

A round that is recorded is not measured again into the same records. The held-out questions are
never read here.
"""

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from math import comb
from pathlib import Path

from coderag.eval.cross_stack import GOLDEN, REPOS, Layer, load_cross
from coderag.eval.cross_stack_report import chains, files_in, load_contexts
from coderag.eval.cross_stack_run import (
    NAMES,
    ContextRecord,
    Searched,
    full_chain,
    save,
    searched,
)
from coderag.eval.front_links import BASELINE, TODAY, Check, moved
from coderag.eval.markdown import table

RECORDS = Path("reports/eval/chain")
REPORT = Path("reports/chain_context.md")
ROUNDS = ("round-1", "round-2", "round-3")
CONTROL = "control"
BOUND = 0.05 / len(ROUNDS)
_FULL, _CONNECTED, _FILES, _LINES = 16, 24, 175, 148
Records = Sequence[ContextRecord]


def sign_test(gained: int, lost: int) -> float:
    """How likely at least so many of the changed questions are gains when neither is better."""
    changed = gained + lost
    return sum(comb(changed, k) for k in range(gained, changed + 1)) / 2**changed


def whole(records: Records) -> set[str]:
    return {record.id for record in records if full_chain(record.arms[TODAY].required)}


def compared(names: Records, arm: Records) -> tuple[list[str], list[str]]:
    """The questions whose full chain is gained and lost."""
    before, after = whole(names), whole(arm)
    return sorted(after - before), sorted(before - after)


def checks(names: Records, arm: Records) -> tuple[Check, ...]:
    """The conditions that are counted; the sign test stands apart."""

    def held(records: Records, layer: str | None, by_lines: bool) -> int:
        return files_in(records, TODAY, layer, by_lines)[0]

    full, connected = chains(arm, TODAY)
    found = [
        Check("1a. full chains", _FULL, full),
        Check("2. connected chains", _CONNECTED, connected),
        Check("3. required files", _FILES, held(arm, None, False)),
        Check("4. required places by lines", _LINES, held(arm, None, True)),
    ]
    for by_lines, what in ((False, "files"), (True, "by lines")):
        for layer in Layer:
            least = held(names, layer.value, by_lines) - 1
            found.append(
                Check(f"5. {layer.value}, {what}", least, held(arm, layer.value, by_lines))
            )
    return tuple(found)


def passes(names: Records, arm: Records) -> bool:
    gained, lost = compared(names, arm)
    enough = all(check.holds for check in checks(names, arm))
    return enough and sign_test(len(gained), len(lost)) <= BOUND


def winner(names: Records, rounds: Mapping[str, Records]) -> str:
    """The value of CONTEXT_LINKS the rule gives. The control is not asked."""
    passed = any(passes(names, rounds[name]) for name in ROUNDS if name in rounds)
    return "chain" if passed else "names"


# --- the report ----------------------------------------------------------------------------------


def _conditions(names: Records, arms: Mapping[str, Records]) -> str:
    def cell(check: Check) -> str:
        return str(check.found) if check.holds else f"**{check.found}**"

    own = checks(names, names)
    found = {name: checks(names, arm) for name, arm in arms.items()}
    rows = [
        [one.name, str(one.needed), str(one.found), *(cell(found[name][n]) for name in arms)]
        for n, one in enumerate(own)
    ]
    marks = []
    for arm in arms.values():
        gained, lost = compared(names, arm)
        p = sign_test(len(gained), len(lost))
        text = f"+{len(gained)} −{len(lost)}, p = {p:.5f}"
        marks.append(text if p <= BOUND else f"**{text}**")
    rows.insert(1, ["1b. sign test", f"p ≤ {BOUND:.4f}", "", *marks])
    rows.append(
        ["**All hold**", "", "", *("yes" if passes(names, a) else "no" for a in arms.values())]
    )
    return table(["Condition", "At least", "`names`", *(f"`{name}`" for name in arms)], rows)


def _questions(names: Records, arms: Mapping[str, Records]) -> str:
    lines = []
    for name, arm in arms.items():
        gained, lost = compared(names, arm)
        lines.append(
            f"- `{name}`: full chains gained {', '.join(gained) or 'none'}; "
            f"lost {', '.join(lost) or 'none'}."
        )
        for by_lines, what in ((False, "files"), (True, "places by lines")):
            came, went = moved(names, arm, by_lines)
            lines.append(
                f"  - {what}: {len(came)} came ({', '.join(came) or 'none'}); "
                f"{len(went)} went ({', '.join(went) or 'none'})."
            )
    return "\n".join(lines)


def _repositories(arms: Mapping[str, Records]) -> str:
    rows = []
    for repo in (*REPOS, None):
        for name, records in arms.items():
            group = [r for r in records if repo is None or r.repo == repo]
            full, connected = chains(group, TODAY)
            full_lines, connected_lines = chains(group, TODAY, by_lines=True)
            cells = [
                "{}/{}".format(*files_in(group, TODAY, layer, by_lines))
                for by_lines in (False, True)
                for layer in (*(one.value for one in Layer), None)
            ]
            tokens = sum(r.arms[TODAY].tokens for r in group) // len(group)
            title = NAMES[repo] if repo else "**All**"
            whole_ones = [str(n) for n in (full, connected, full_lines, connected_lines)]
            rows.append([title, f"`{name}`", *whole_ones, *cells, str(tokens)])
    layers = [*(layer.value for layer in Layer), "all"]
    heads = [*layers, *(f"{layer}, lines" for layer in layers)]
    found = ["Full", "Connected", "Full, lines", "Connected, lines"]
    return table(["Repository", "Links", *found, *heads, "Tokens"], rows)


def _against_control(arms: Mapping[str, Records]) -> str:
    """What the look at the question adds to the walk."""
    lines = []
    for name in (name for name in arms if name != CONTROL and CONTROL in arms):
        gained, lost = compared(arms[CONTROL], arms[name])
        p = sign_test(len(gained), len(lost))
        lines.append(
            f"- `{name}` against the control: full chains gained {', '.join(gained) or 'none'}; "
            f"lost {', '.join(lost) or 'none'} (p = {p:.5f})."
        )
    return "\n".join(lines) or "The control is not measured yet."


def render(names: Records, arms: Mapping[str, Records]) -> str:
    chosen = winner(names, arms)
    parts = [
        "# The chain of a question in its context",
        "Made by `python -m coderag.eval.chain_context` from the records in `reports/eval/chain/`. "
        "The rule is in [eval/README.md](../eval/README.md); the 45 golden questions, arm `today`. "
        f"At most {len(ROUNDS)} rounds; the control divides evenly at every fork and cannot be "
        "chosen.",
        "## The rule",
        _conditions(names, arms),
        f"A number in bold misses its condition. The rule gives `CONTEXT_LINKS={chosen}`.",
        "## Questions and places that changed",
        _questions(names, arms),
        "## What the question adds at a fork",
        _against_control(arms),
        "## By repository and layer",
        _repositories({"names": names, **arms}),
    ]
    return "\n\n".join(parts) + "\n"


# --- the runs ------------------------------------------------------------------------------------


def run(name: str, records: Path) -> bool:
    """Build and keep the contexts of a round; whether `names` is still the baseline."""
    questions = load_cross(GOLDEN)

    def with_links(one: Searched, links: str, asks: bool = True) -> Searched:
        settings = one.repo.settings.model_copy(update={"context_links": links})
        return replace(one, asks_at_forks=asks, repo=replace(one.repo, settings=settings))

    with searched() as repos:
        names = {key: with_links(one, "names") for key, one in repos.items()}
        before = [names[question.repo].measure(question) for question in questions]
        today = records / "names.json"
        save(today, [asdict(record) for record in before])
        same = today.read_bytes() == BASELINE.read_bytes()
        if same:
            today.unlink()  # the baseline is there already
        if same:
            arm = {key: with_links(one, "chain", name != CONTROL) for key, one in repos.items()}
            made = [arm[question.repo].measure(question) for question in questions]
            save(records / f"{name}.json", [asdict(record) for record in made])
    return same


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.chain_context")
    parser.add_argument("--records", type=Path, default=RECORDS)
    commands = parser.add_subparsers(dest="command", required=True)
    runs = commands.add_parser("run", help="build the contexts of a round or of the control")
    runs.add_argument("name", choices=(*ROUNDS, CONTROL))
    report = commands.add_parser("report", help="write the report from the records")
    report.add_argument("-o", "--output", type=Path, default=REPORT)
    given = parser.parse_args(argv)
    if given.command == "run":
        if (given.records / f"{given.name}.json").exists():
            print(f"{given.name} has been measured; its records are not written again")
            return 1
        same = run(given.name, given.records)
        print(f"names against {BASELINE.as_posix()}: {'identical' if same else 'DIFFERENT'}")
        if not same:
            print("the chain was not measured")
            return 1
    names = load_contexts(BASELINE)
    arms = {
        name: load_contexts(given.records / f"{name}.json")
        for name in (*ROUNDS, CONTROL)
        if (given.records / f"{name}.json").exists()
    }
    text = render(names, arms)
    if given.command == "report":
        given.output.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text)
    print(f"the rule gives CONTEXT_LINKS={winner(names, arms)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
