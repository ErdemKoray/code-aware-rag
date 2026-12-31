"""How far the links of the symbol graph lead from the front end (S30).

`coderag.eval.reach` starts at the endpoint. This starts where the user does: at the definition that
holds the first `ui` place a question of the cross-stack golden set needs. It follows what that
definition calls and shows, goes from a call to an API to the endpoint that answers it (only where
the linker is sure, `matched`), and from there along the links behind the API. Steps are counted
from the endpoint, so step 0, the file of the endpoint itself, stands apart. What is counted is
written in eval/README.md.

    python -m coderag.eval.reach_front -o reports/eval/links/reach.md

The same graph is walked in a few other ways too, to show what the start, the links of data and the
choice of an endpoint are worth. Nothing is searched and nothing is sent.
"""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from coderag.eval.markdown import table
from coderag.eval.reach import (
    LAYERS,
    QUESTIONS,
    Links,
    Place,
    endpoint_of,
    missing,
    place_name,
    places_of,
    share,
    sizes_of,
)
from coderag.graph.schema import open_graph

REPOS = ("tempo", "openstudy", "bucketwise")
GRAPHS = "data/index/repos/{repo}/graph.sqlite"
CAUSES = Path("eval/links/reach_causes.json")
_STEPS = 5  # the columns ≤ 0 to ≤ 4, as in sprint 29


@dataclass(frozen=True, slots=True)
class Walk:
    """One way through the graph."""

    name: str
    start: Literal["first", "every", "endpoint"] = "first"
    with_data: bool = True
    only_entry: bool = False  # only through the endpoint the question is about


DEFINITION = Walk("from the first `ui` place, through any endpoint (the definition)")
WALKS = (
    DEFINITION,
    Walk("the same without the links of data", with_data=False),
    Walk("the same, only through the endpoint of the question", only_entry=True),
    Walk("from every `ui` place of the question, through any endpoint", start="every"),
    Walk("from the endpoint of the question itself", start="endpoint"),
)


@dataclass(frozen=True, slots=True)
class Way:
    """What one question reaches on a walk."""

    question: str
    endpoints: int  # how many the start leads to
    to_entry: int | None  # links from the start to the endpoint of the question, that one included
    front_files: int  # files passed before an endpoint
    sizes: list[int]  # files reached behind the endpoints, by step
    places: list[Place]


@dataclass(frozen=True, slots=True)
class _Endpoint:
    symbol: int
    via: tuple[str, ...]  # from the start to the endpoint
    links: int


def _standing_on(links: Links, places: Iterable[Any]) -> dict[int, tuple[str, ...]]:
    """The innermost definitions that hold a line of these places."""
    found: dict[int, tuple[str, ...]] = {}
    for place in places:
        here = [
            node
            for node in links.in_file(place["file"])
            if node.start <= place["end"] and place["start"] <= node.end
        ]
        for node in here:
            if not any(o is not node and node.start <= o.start and o.end <= node.end for o in here):
                found[node.id] = (node.qualname,)
    return found


def _answers(connection: sqlite3.Connection) -> dict[int, list[tuple[str, int]]]:
    """For each definition that calls the API the endpoints that surely answer: their name and the
    function (or the definition an endpoint without a name of its own stands in)."""
    found: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for caller, method, path, symbol in connection.execute(
        "SELECT a.symbol_id, e.method, e.path, COALESCE(e.handler_id, e.symbol_id)"
        " FROM api_calls a JOIN api_links l ON l.call_id = a.id"
        " JOIN api_link_endpoints o ON o.call_id = a.id JOIN endpoints e ON e.id = o.endpoint_id"
        " WHERE l.status = 'matched' ORDER BY a.start_line, a.id, o.position"
    ):
        found[caller].append((f"{method} {path}", symbol))
    return found


def walk(connection: sqlite3.Connection, questions: Sequence[Any], how: Walk) -> list[Way]:
    links = Links(connection, how.with_data)
    answers = _answers(connection)
    ways = []
    for question in questions:
        entry = endpoint_of(connection, question["entry"])
        endpoints: dict[int, _Endpoint] = {}
        front_files = 0
        if how.start == "endpoint":
            by_hand = [item for item in question["required"] if item["layer"] == "api"]
            starts = (
                {entry: (links.nodes[entry].qualname,)}
                if entry is not None
                else _standing_on(links, by_hand)
            )
            endpoints = {symbol: _Endpoint(symbol, via, 0) for symbol, via in starts.items()}
        else:
            pages = [item for item in question["required"] if item["layer"] == "ui"]
            front = links.follow(_standing_on(links, pages[:1] if how.start == "first" else pages))
            front_files = len({links.nodes[symbol].path for symbol in front})
            for symbol, reached in front.items():
                for name, handler in answers.get(symbol, ()):
                    if how.only_entry and handler != entry:
                        continue
                    if handler not in endpoints:
                        via = (*reached.via, name)
                        endpoints[handler] = _Endpoint(handler, via, reached.step + 1)
        behind = links.follow(
            {
                one.symbol: (*one.via, links.nodes[one.symbol].qualname)
                if how.start != "endpoint"
                else one.via
                for one in endpoints.values()
            }
        )
        ways.append(
            Way(
                question["id"],
                len(endpoints),
                endpoints[entry].links if entry in endpoints else None,
                front_files,
                sizes_of(links, behind),
                places_of(links, question, behind),
            )
        )
    return ways


def _middle(values: Sequence[int]) -> str:
    ordered = sorted(values)
    if not ordered:
        return "–"
    return f"{ordered[len(ordered) // 2]} ({ordered[0]}–{ordered[-1]})"


def _by_steps(made: Mapping[str, list[Way]], by_lines: bool) -> str:
    rows = []
    for repo, ways in made.items():
        for layer in LAYERS:
            places = [p for way in ways for p in way.places if p.layer == layer]
            reached = [p.by_lines if by_lines else p.by_file for p in places]
            within = [
                share(sum(one is not None and one.step <= step for one in reached), len(places))
                for step in range(_STEPS)
            ]
            every = share(sum(one is not None for one in reached), len(places))
            rows.append([repo, layer, *within, f"**{every}**"])
    heads = ["Step 0", *(f"≤ {step}" for step in range(1, _STEPS)), "Any step"]
    return table(["Repository", "Layer", *heads], rows)


def _to_the_endpoint(made: Mapping[str, list[Way]]) -> str:
    rows = []
    for repo, ways in made.items():
        rows.append(
            [
                repo,
                share(sum(way.endpoints > 0 for way in ways), len(ways)),
                share(sum(way.to_entry is not None for way in ways), len(ways)),
                _middle([way.to_entry for way in ways if way.to_entry is not None]),
                _middle([way.endpoints for way in ways]),
                _middle([way.front_files for way in ways]),
            ]
        )
    heads = [
        "Repository",
        "Reach an endpoint",
        "Reach the one of their `entry`",
        "Links to that one",
        "Endpoints reached",
        "Files of the front end on the way",
    ]
    return table(heads, rows)


def _sizes(made: Mapping[str, list[Way]]) -> str:
    rows = [
        [repo, *(_middle([way.sizes[step] for way in ways]) for step in range(7))]
        for repo, ways in made.items()
    ]
    return table(["Repository", *(f"Step {step}" for step in range(7))], rows)


def _others(all_walks: Mapping[str, Mapping[str, list[Way]]]) -> str:
    rows = []
    for name, made in all_walks.items():
        for repo, ways in made.items():
            cells = []
            for by_lines in (False, True):
                for layer in LAYERS:
                    places = [p for way in ways for p in way.places if p.layer == layer]
                    reached = [p.by_lines if by_lines else p.by_file for p in places]
                    count = sum(one is not None for one in reached)
                    cells.append(f"{count}/{len(places)}")
            files = [sorted(way.sizes[step] for way in ways) for step in (1, 2, 3)]
            middles = [str(counts[len(counts) // 2]) if counts else "–" for counts in files]
            rows.append([name, repo, *cells, " / ".join(middles)])
    heads = [
        "Walk",
        "Repository",
        "Service, files",
        "Data, files",
        "Service, lines",
        "Data, lines",
        "Files reached, median, at 1 / 2 / 3 steps",
    ]
    return table(heads, rows)


def _way_of(place: Place) -> str:
    return " → ".join(place.by_file.via) if place.by_file is not None else "–"


def _missing(made: Mapping[str, list[Way]], causes: Mapping[str, str]) -> list[str]:
    """What is not reached, with the cause that was found by reading the code. A cause that holds
    for all of a repository is given under its name, once."""
    alone, whole = [], []
    for repo, ways in made.items():
        lost = [p for way in ways for p in way.places if p.by_lines is None]
        if repo in causes and lost:
            whole.append(f"`{repo}`, all {len(lost)} places: {causes[repo]}")
        else:
            alone += lost
    return [part for part in (missing(alone, causes), *whole) if part] or ["Nothing."]


def render(all_walks: Mapping[str, Mapping[str, list[Way]]], causes: Mapping[str, str]) -> str:
    made = all_walks[DEFINITION.name]
    asked = {
        layer: sum(p.layer == layer for ways in made.values() for way in ways for p in way.places)
        for layer in LAYERS
    }
    parts = [
        "# From the front end to the files behind the API",
        "Made by `python -m coderag.eval.reach_front` from the symbol graphs; no search, no model."
        " What is counted is defined in [eval/README.md](../../../eval/README.md). The walk starts"
        " at the definition that holds the first `ui` place a question of the cross-stack golden"
        " set needs, goes from a call to the endpoint that answers it (`matched` only), and on"
        f" along the links behind the API. {sum(map(len, made.values()))} questions, "
        + " and ".join(f"{count} files of `{layer}`" for layer, count in asked.items())
        + " (a file is counted once for each question and layer that needs it).",
        "**Steps are counted from the endpoint.** Step 0 is the file of the endpoint itself.",
        "## Files reached",
        _by_steps(made, by_lines=False),
        "## Places reached: a definition that holds the required lines",
        _by_steps(made, by_lines=True),
        "## From the front end to the endpoint",
        "Median (range) over the questions; the link from the call to the endpoint is counted.",
        _to_the_endpoint(made),
        "## All the files reached behind the endpoints, needed or not",
        _sizes(made),
        "## Other ways through the same graph",
        "Not part of the definition; they show what the start, the links of data and the choice of"
        " an endpoint are worth. Files and lines are those reached in any number of steps. A"
        " repository without endpoints starts the last walk at the `api` places of the question, as"
        " if an adapter had found them.",
        _others(all_walks),
        "## The way to each file",
    ]
    rows = []
    for ways in made.values():
        for place in (p for way in ways for p in way.places):
            if place.by_file is None:
                continue
            at = str(place.by_lines.step) if place.by_lines is not None else "–"
            rows.append([place_name(place), str(place.by_file.step), at, _way_of(place)])
    heads = ["Needed", "Steps", "To the lines", "Way to the file"]
    parts.append(table(heads, rows) if rows else "None.")
    parts += ["## What is not reached", *_missing(made, causes)]
    return "\n\n".join(parts) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.reach_front")
    parser.add_argument("--graphs", default=GRAPHS, help="where the graph of a {repo} is")
    parser.add_argument("--repo", action="append", help="only this one; can be given several times")
    parser.add_argument("-o", "--output", type=Path, help="write the report to this file")
    args = parser.parse_args(argv)
    questions = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines()]
    causes = json.loads(CAUSES.read_text(encoding="utf-8")) if CAUSES.exists() else {}
    all_walks: dict[str, dict[str, list[Way]]] = {how.name: {} for how in WALKS}
    for repo in args.repo or REPOS:
        connection = open_graph(Path(args.graphs.format(repo=repo)))
        try:
            own = [one for one in questions if one["repo"] == repo]
            for how in WALKS:
                all_walks[how.name][repo] = walk(connection, own, how)
        finally:
            connection.close()
    report = render(all_walks, causes)
    if args.output is None:
        print(report)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report, encoding="utf-8", newline="\n")
        print(f"wrote {args.output.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
