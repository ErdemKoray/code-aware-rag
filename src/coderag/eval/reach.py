"""How far the links of the symbol graph lead from an endpoint (S29).

A question of the cross-stack golden set names the endpoint it is about and the places its answer
needs. Starting from the method that answers the endpoint, this follows the links of the graph and
says which of the files behind it are reached, in how many steps, and how many files are reached
altogether: a context can only be widened along links that are there, and only as far as they stay
few.

    python -m coderag.eval.reach --graph data/index/repos/tempo/graph.sqlite -o report.md

A link is a call that was resolved, a method that can run behind an interface, what FastAPI runs
before a function (`Depends`), or the entity and the context of a use of the database. Nothing is
searched and nothing is sent. The way from the front end is measured by `coderag.eval.reach_front`.
"""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coderag.adapters.records import UrlPath
from coderag.eval.markdown import table
from coderag.graph.schema import open_graph

QUESTIONS = Path("eval/cross_stack.jsonl")
LAYERS = ("service", "data")
CALLS, ALL = "calls", "calls and data"
_MAX_STEPS = 12
# How a method that builds an object is called: in C#, in TypeScript and in Python.
_MAKERS = ("{name}", "constructor", "__init__")


@dataclass(frozen=True, slots=True)
class Node:
    id: int
    path: str
    qualname: str
    kind: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Reached:
    step: int
    via: tuple[str, ...]  # the names from the endpoint to the symbol


@dataclass(frozen=True, slots=True)
class Place:
    question: str
    layer: str
    file: str
    lines: tuple[tuple[int, int], ...]
    by_file: Reached | None  # the first symbol of the file that is reached
    by_lines: Reached | None  # the first one that has a line of the place
    linked_from: tuple[str, ...] = ()  # what else in the program leads into the file


@dataclass(slots=True)
class Result:
    links: str
    places: list[Place] = field(default_factory=list)
    # question -> step -> how many files are reached up to there
    sizes: dict[str, list[int]] = field(default_factory=dict)
    starts: dict[str, str] = field(default_factory=dict)


class Links:
    """The links of a graph, by symbol."""

    def __init__(self, connection: sqlite3.Connection, with_data: bool) -> None:
        self.nodes = {
            row[0]: Node(*row)
            for row in connection.execute(
                "SELECT s.id, f.path, s.qualname, s.kind, s.start_line, s.end_line FROM symbols s"
                " JOIN files f ON f.id = s.file_id"
            )
        }
        self._in_file: dict[str, list[Node]] = defaultdict(list)
        for node in self.nodes.values():
            if node.kind != "module":
                self._in_file[node.path].append(node)
        self.tests = {row[0] for row in connection.execute("SELECT path FROM files WHERE is_test")}
        self._out: dict[int, dict[int, None]] = defaultdict(dict)
        self._into: dict[str, dict[str, None]] = defaultdict(dict)
        edges = [
            "SELECT caller_id, target_id FROM calls WHERE target_id IS NOT NULL ORDER BY id",
            "SELECT c.caller_id, o.target_id FROM call_candidates o JOIN calls c"
            " ON c.id = o.call_id ORDER BY o.call_id, o.position",
            "SELECT owner_id, target_id FROM depends WHERE target_id IS NOT NULL ORDER BY id",
        ]
        if with_data:
            edges += [
                "SELECT symbol_id, entity_id FROM data_access WHERE entity_id IS NOT NULL"
                " ORDER BY start_line, id",
                "SELECT symbol_id, store_id FROM data_access WHERE store_id IS NOT NULL"
                " ORDER BY start_line, id",
            ]
        for query in edges:
            for source, target in connection.execute(query):
                self._add(source, target)
        # A class that is built runs its constructor.
        named = {(n.path, n.qualname): n.id for n in self.nodes.values() if n.kind == "method"}
        for node in list(self.nodes.values()):
            if node.kind not in ("class", "struct"):
                continue
            own = node.qualname.rpartition(".")[2]
            for name in _MAKERS:
                maker = named.get((node.path, f"{node.qualname}.{name.format(name=own)}"))
                if maker is not None:
                    self._out[node.id][maker] = None

    def _add(self, source: int, target: int) -> None:
        self._out[source][target] = None
        one, other = self.nodes[source], self.nodes[target]
        if one.path != other.path and one.path not in self.tests:
            self._into[other.path][f"{one.path}::{one.qualname}"] = None

    def in_file(self, path: str) -> Sequence[Node]:
        return self._in_file.get(path, ())

    def into(self, path: str) -> tuple[str, ...]:
        return tuple(self._into.get(path, ()))

    def from_(self, start: int) -> dict[int, Reached]:
        return self.follow({start: (self.nodes[start].qualname,)})

    def follow(self, starts: Mapping[int, tuple[str, ...]]) -> dict[int, Reached]:
        """Everything the links lead to from these symbols, given with the names on the way to
        them, the nearest first."""
        found = {start: Reached(0, via) for start, via in starts.items()}
        edge = list(found)
        for step in range(1, _MAX_STEPS + 1):
            following = []
            for source in edge:
                for target in self._out.get(source, ()):
                    if target not in found:
                        names = (*found[source].via, self.nodes[target].qualname)
                        found[target] = Reached(step, names)
                        following.append(target)
            edge = following
        return found


def endpoint_of(connection: sqlite3.Connection, entry: str) -> int | None:
    """The symbol that answers an entry such as `GET /shoes/{id:guid}`: the handler, or for a
    function written in place the method it stands in."""
    method, _, path = entry.partition(" ")
    template = UrlPath.of(path).template.lower()
    rows = connection.execute(
        "SELECT template, handler_id, symbol_id FROM endpoints WHERE method IN (?, 'ANY')",
        (method,),
    )
    for found, handler, owner in rows:
        if found.lower() == template:
            return int(handler if handler is not None else owner)
    return None


def _first(found: Mapping[int, Reached], ids: Iterable[int]) -> Reached | None:
    return min((found[i] for i in ids if i in found), key=lambda one: one.step, default=None)


def sizes_of(links: Links, found: Mapping[int, Reached]) -> list[int]:
    """How many files are reached within each number of steps."""
    steps: dict[str, int] = {}
    for symbol, reached in found.items():
        path = links.nodes[symbol].path
        steps[path] = min(steps.get(path, reached.step), reached.step)
    return [sum(step <= limit for step in steps.values()) for limit in range(_MAX_STEPS + 1)]


def places_of(links: Links, question: Any, found: Mapping[int, Reached]) -> list[Place]:
    """The places a question needs behind the API, with how they are reached."""
    wanted: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    for item in question["required"]:
        if item["layer"] in LAYERS:
            wanted[item["layer"], item["file"]].append((item["start"], item["end"]))
    places = []
    for (layer, file), lines in wanted.items():
        nodes = links.in_file(file)
        inside = [
            n.id
            for n in nodes
            if any(n.start <= end and start <= n.end for start, end in lines)
            and not any(o is not n and n.start <= o.start and o.end <= n.end for o in nodes)
        ]
        place = Place(
            question["id"],
            layer,
            file,
            tuple(lines),
            _first(found, (n.id for n in nodes)),
            _first(found, inside),
            links.into(file),
        )
        places.append(place)
    return places


def measure(connection: sqlite3.Connection, questions: Sequence[Any], with_data: bool) -> Result:
    links = Links(connection, with_data)
    result = Result(ALL if with_data else CALLS)
    for question in questions:
        start = endpoint_of(connection, question["entry"])
        found = links.from_(start) if start is not None else {}
        if start is not None:
            node = links.nodes[start]
            result.starts[question["id"]] = f"{node.path}::{node.qualname}"
        result.sizes[question["id"]] = sizes_of(links, found)
        result.places += places_of(links, question, found)
    return result


def share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "–"


def _steps(result: Result, by_lines: bool) -> str:
    """How many of the places are reached within each number of steps."""
    rows = []
    reached = [p.by_lines if by_lines else p.by_file for p in result.places]
    last = max((one.step for one in reached if one is not None), default=0)
    for layer in LAYERS:
        own = [r for p, r in zip(result.places, reached, strict=True) if p.layer == layer]
        cells = [
            share(sum(one is not None and one.step <= step for one in own), len(own))
            for step in range(last + 1)
        ]
        rows.append([layer, *cells])
    return table(["Layer", *(f"≤ {step}" for step in range(last + 1))], rows)


def _sizes(result: Result) -> str:
    many = list(result.sizes.values())
    cells = []
    for step in range(7):
        counts = sorted(sizes[step] for sizes in many)
        cells.append(f"{counts[len(counts) // 2]} ({counts[0]}–{counts[-1]})")
    return table(["Steps", *map(str, range(7))], [["Files, median (range)", *cells]])


def place_name(place: Place) -> str:
    return f"{place.question} · {place.layer} · `{place.file}`"


def missing(places: Iterable[Place], causes: Mapping[str, str]) -> str:
    """The places that are not reached, each with the cause that was found by reading the code."""
    rows = []
    for place in places:
        what = "the file" if place.by_file is None else "the lines"
        cause = causes.get(f"{place.question} {place.file}", "not looked at")
        shown = [f"`{name.rpartition('/')[2]}`" for name in place.linked_from[:4]]
        more = len(place.linked_from) - len(shown)
        others = ", ".join(shown) + (f" and {more} more" if more > 0 else "")
        rows.append([place_name(place), what, cause, others or "nothing"])
    return table(["Needed", "Not reached", "Why", "Linked to from"], rows) if rows else ""


def render(results: Sequence[Result], causes: Mapping[str, str]) -> str:
    whole = results[-1]
    parts = [
        "# From the endpoint to the files behind it: tempo",
        "Made by `python -m coderag.eval.reach` from the symbol graph; no search, no model. The"
        " start is the method that answers the endpoint a question of the cross-stack golden set"
        f" names. {len(whole.sizes)} questions, {len(whole.places)} files (a file is counted once"
        " for each question and layer that needs it). Step 0 is the file of the endpoint itself.",
    ]
    lost = [q for q in whole.sizes if q not in whole.starts]
    parts.append(
        f"Endpoints found in the graph: {len(whole.starts)} of {len(whole.sizes)}"
        + (f"; not found: {', '.join(lost)}." if lost else ".")
    )
    for result in results:
        parts.append(f"## Following {result.links}")
        parts.append("Files reached, by the number of steps:")
        parts.append(_steps(result, by_lines=False))
        parts.append("Places reached: a definition that holds the required lines:")
        parts.append(_steps(result, by_lines=True))
        parts.append("All the files that are reached, needed or not:")
        parts.append(_sizes(result))
    parts.append("## The way to each file")
    rows = []
    for place in whole.places:
        one = place.by_file
        way = " → ".join(one.via) if one is not None else "–"
        at = place.by_lines.step if place.by_lines is not None else "–"
        rows.append([place_name(place), str(one.step if one else "–"), str(at), way])
    parts.append(table(["Needed", "Steps", "To the lines", "Way to the file"], rows))
    parts.append("## What is not reached")
    parts.append(missing([p for p in whole.places if p.by_lines is None], causes) or "Nothing.")
    return "\n\n".join(parts) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.reach")
    parser.add_argument("--graph", type=Path, required=True, help="the graph of the repository")
    parser.add_argument("--repo", default="tempo", help="whose questions of the golden set")
    parser.add_argument(
        "--causes", type=Path, help='JSON: "question file" -> why it is not reached'
    )
    parser.add_argument("-o", "--output", type=Path, help="write the report to this file")
    args = parser.parse_args(argv)
    lines = QUESTIONS.read_text(encoding="utf-8").splitlines()
    questions = [one for one in map(json.loads, lines) if one["repo"] == args.repo]
    causes = json.loads(args.causes.read_text(encoding="utf-8")) if args.causes else {}
    connection = open_graph(args.graph)
    try:
        results = [measure(connection, questions, with_data) for with_data in (False, True)]
    finally:
        connection.close()
    report = render(results, causes)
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
