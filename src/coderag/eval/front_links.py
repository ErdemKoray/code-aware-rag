"""Which links of TypeScript and JavaScript enter a context: the measurement of sprint 28.

The rule is in eval/README.md ("May the new links enter the context?"), committed before. The
contexts of the 45 cross-stack golden questions are built with each value of CONTEXT_LINKS; the
question vectors come from the cache and nothing is written by a model.

    python -m coderag.eval.front_links run
    python -m coderag.eval.front_links report

The held-out questions are never read here.
"""

import argparse
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from coderag.eval.cross_stack import GOLDEN, REPOS, Layer, load_cross
from coderag.eval.cross_stack_report import chains, files_in, load_contexts
from coderag.eval.cross_stack_run import ARMS, NAMES, RUNS, ContextRecord, save, searched
from coderag.eval.markdown import table
from coderag.graph.related import LINKS

RECORDS = Path("reports/eval/front_links")
REPORT = Path("reports/front_links.md")
BASELINE = RUNS / "contexts.json"
TODAY = ARMS[0]
Records = Sequence[ContextRecord]


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    needed: int
    found: int

    @property
    def holds(self) -> bool:
        return self.found >= self.needed


def checks(records: Records) -> tuple[Check, ...]:
    """The conditions an arm must all meet."""

    def files(layer: Layer | None = None, by_lines: bool = False) -> int:
        return files_in(records, TODAY, layer and layer.value, by_lines)[0]

    return (
        Check("full chains", 10, chains(records, TODAY)[0]),
        Check("files", 169, files()),
        Check("ui files", 90, files(Layer.UI)),
        Check("ui by lines", 80, files(Layer.UI, by_lines=True)),
        Check("api files", 31, files(Layer.API)),
        Check("service files", 33, files(Layer.SERVICE)),
        Check("data files", 32, files(Layer.DATA)),
    )


def winner(arms: Mapping[str, Records]) -> str:
    """The value of CONTEXT_LINKS the rule gives: `names` when no arm passes."""
    best, best_score = "names", (-1, -1)
    for name in ("resolved", "requests"):  # a full tie is for the first
        found = checks(arms[name])
        if not all(check.holds for check in found):
            continue
        by_name = {check.name: check.found for check in found}
        score = (by_name["ui by lines"], by_name["ui files"])
        if score > best_score:
            best, best_score = name, score
    return best


def places(records: Records, by_lines: bool) -> dict[tuple[str, str, int], bool]:
    """The required places of today's context: question, file and place in the list."""
    return {
        (record.id, item.file, number): item.in_lines if by_lines else item.in_file
        for record in records
        for number, item in enumerate(record.arms[TODAY].required)
    }


def moved(before: Records, after: Records, by_lines: bool) -> tuple[list[str], list[str]]:
    """The places that came and those that went, as `question file`."""
    then, now = places(before, by_lines), places(after, by_lines)
    came = [f"{key[0]} `{key[1]}`" for key in then if now[key] and not then[key]]
    went = [f"{key[0]} `{key[1]}`" for key in then if then[key] and not now[key]]
    return came, went


def _cell(records: Records, layer: str | None, by_lines: bool) -> str:
    return "{}/{}".format(*files_in(records, TODAY, layer, by_lines))


def _layers(arms: Mapping[str, Records], by_lines: bool) -> str:
    rows = []
    for repo in (*REPOS, None):
        for name, records in arms.items():
            group = [r for r in records if repo is None or r.repo == repo]
            full = chains(group, TODAY, by_lines)[0]
            rows.append(
                [
                    NAMES[repo] if repo else "**All**",
                    f"`{name}`",
                    f"{full}/{len(group)}",
                    *(_cell(group, layer.value, by_lines) for layer in Layer),
                    _cell(group, None, by_lines),
                ]
            )
    header = ["Repository", "Links", "Full chains", *(layer.value for layer in Layer), "All"]
    return table(header, rows)


def render(arms: Mapping[str, Records]) -> str:
    rows = [
        [first.name, str(first.needed)]
        + [
            f"{check.found}" if check.holds else f"**{check.found}**"
            for check in (checks(arms[name])[number] for name in LINKS)
        ]
        for number, first in enumerate(checks(arms["names"]))
    ]
    changes = []
    for name in ("resolved", "requests"):
        for by_lines, what in ((False, "files"), (True, "places by lines")):
            came, went = moved(arms["names"], arms[name], by_lines)
            changes.append(
                f"- `{name}`, {what}: {len(came)} came ({', '.join(came) or 'none'}); "
                f"{len(went)} went ({', '.join(went) or 'none'})."
            )
    chosen = winner(arms)
    parts = [
        "# Links of the front end in the context",
        "Made by `python -m coderag.eval.front_links` from the records in "
        "`reports/eval/front_links/`. The rule and the meaning of the settings are in "
        "[eval/README.md](../eval/README.md); the 45 golden questions, arm `today`.",
        "## The rule",
        table(["Condition", "At least", *(f"`{name}`" for name in LINKS)], rows),
        "A number in bold misses its condition. " + f"The rule gives `CONTEXT_LINKS={chosen}`.",
        "## Required files by layer",
        _layers(arms, by_lines=False),
        "## Required places by lines",
        _layers(arms, by_lines=True),
        "## What changed against `names`",
        "\n".join(changes),
    ]
    return "\n\n".join(parts) + "\n"


def run(records: Path, baseline: Path) -> bool:
    """Build the contexts of every setting; whether `names` is the baseline, byte for byte."""
    questions = load_cross(GOLDEN)
    with searched() as repos:
        for links in LINKS:
            chosen = {
                name: replace(
                    one,
                    repo=replace(
                        one.repo,
                        settings=one.repo.settings.model_copy(update={"context_links": links}),
                    ),
                )
                for name, one in repos.items()
            }
            made = [chosen[question.repo].measure(question) for question in questions]
            save(records / f"{links}.json", [asdict(record) for record in made])
    return (records / "names.json").read_bytes() == baseline.read_bytes()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.front_links")
    parser.add_argument("--records", type=Path, default=RECORDS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="build the contexts with each setting")
    report = commands.add_parser("report", help="write the report from the records")
    report.add_argument("-o", "--output", type=Path, default=REPORT)
    given = parser.parse_args(argv)
    if given.command == "run":
        same = run(given.records, BASELINE)
        print(f"names against {BASELINE.as_posix()}: {'identical' if same else 'DIFFERENT'}")
        return 0 if same else 1
    arms = {name: load_contexts(given.records / f"{name}.json") for name in LINKS}
    given.output.write_text(render(arms), encoding="utf-8", newline="\n")
    print(f"the rule gives CONTEXT_LINKS={winner(arms)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
