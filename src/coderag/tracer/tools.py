"""The tools of the tracer: four to look with, two to write down what was found. None can write to
the disk, run anything or reach the network, and what they show is counted as seen.

What a tool is given comes from a model that has read the code of a repository, so nothing in it is
trusted: every value is checked here, and a path is only ever looked up in the index.
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coderag.context.chain import Layer
from coderag.graph.query import SymbolInfo, find_symbols
from coderag.service.errors import ServiceError
from coderag.tracer.chain import MAX_TEXT, Chain, Missing, Refused, TraceLink
from coderag.tracer.edges import Edges, Relation
from coderag.tracer.files import RepoFiles

READ_LINES = 200  # of one call
READ_CHARS = 20_000
LINE_CHARS = 400  # a longer line (a bundle, data) is cut
HITS = 8
HIT_LINES = 6  # of each result, to see what it is
MATCHES = 20
RELATIONS = 25  # of one direction
ONWARD = (Layer.ENDPOINT, Layer.SERVICE)
ONWARD_LINES = 10  # of one link
SAME_NAME = 4  # definitions shown with their links; of more only the places
LAYERS = [layer.value for layer in Layer]


@dataclass(frozen=True, slots=True)
class Place:
    """A search result: a place, not its text. What is shown is read from the file."""

    path: str
    start_line: int
    end_line: int
    name: str


Search = Callable[[str], Sequence[Place]]


def _tool(name: str, description: str, required: list[str], /, **fields: Any) -> dict[str, Any]:
    schema = {
        "type": "object",
        "properties": fields,
        "required": required,
        "additionalProperties": False,
    }
    return {"name": name, "description": description, "input_schema": schema}


def _string(description: str, **more: Any) -> dict[str, Any]:
    return {"type": "string", "description": description, **more}


def _number(description: str) -> dict[str, Any]:
    return {"type": "integer", "description": description}


_LAYER = _string("The layer of the step.", enum=LAYERS)
LOOKING = ("search", "read", "symbols", "links")
TOOLS: list[dict[str, Any]] = [
    _tool(
        "search",
        "Search the repository. By default by meaning and by words: describe the code you look "
        "for. With exact=true the files that hold exactly this text are listed line by line: use "
        "it for a route, a table, a key or a name.",
        ["query"],
        query=_string("What to look for."),
        exact={"type": "boolean", "description": "Look for this very text."},
        under=_string("Only files whose path begins with this (only with exact=true)."),
    ),
    _tool(
        "read",
        f"Read lines of a file, at most {READ_LINES} at once.",
        ["path", "start"],
        path=_string("The path exactly as it was shown to you."),
        start=_number("The first line."),
        end=_number("The last line."),
    ),
    _tool(
        "symbols",
        "Find where a function, class, component or method is defined, by its name.",
        ["name"],
        name=_string("A name, `Class.method`, or `path::name`."),
    ),
    _tool(
        "links",
        "Follow what the code graph knows of a definition. direction=out: what it calls, the "
        "endpoint its request goes to, what is injected, the data it uses. direction=in: what "
        "leads to it. A link marked `possible` is a candidate: read the code to be sure.",
        ["name", "direction"],
        name=_string("As for symbols; `path::name` when several share the name."),
        direction=_string("Which way.", enum=["out", "in"]),
    ),
    _tool(
        "add_link",
        "Record one step of the chain as soon as you have seen its lines. The lines are checked; "
        "lines you were not shown are refused. Links are numbered 1, 2, 3 in the order you record "
        "them, also within one reply.",
        ["layer", "path", "start", "end", "explanation", "previous"],
        layer=_LAYER,
        path=_string("The file, exactly as it was shown."),
        start=_number("The first line of the step."),
        end=_number("The last line: the smallest range that shows the step."),
        explanation=_string("What happens here, in one sentence."),
        previous=_number("The number of the link that leads to this step; 0 where a chain begins."),
        relation=_string("How the previous step leads here, in a few words."),
    ),
    _tool(
        "finish",
        "End the trace, when the chain is complete or what is missing cannot be found.",
        ["summary"],
        summary=_string("The answer in at most 80 words, without citations."),
        missing={
            "type": "array",
            "description": "Steps of the chain that you looked for and did not find.",
            "items": {
                "type": "object",
                "properties": {
                    "layer": _LAYER,
                    "what": _string("What is missing."),
                    "looked_in": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "The numbers of the calls that looked for it.",
                    },
                },
                "required": ["layer", "what", "looked_in"],
                "additionalProperties": False,
            },
        },
    ),
]


@dataclass(frozen=True, slots=True)
class Result:
    text: str
    ok: bool = True
    link: TraceLink | None = None  # of add_link
    finished: bool = False


class Toolbox:
    def __init__(
        self,
        files: RepoFiles,
        graph: sqlite3.Connection | None,
        search: Search,
        chain: Chain,
    ) -> None:
        self._files = files
        self._graph = graph
        self._edges = Edges(graph) if graph is not None else None
        self._search = search
        self.chain = chain
        self.looked: list[str] = []  # every call that looked for something; its number is the place
        self._told: set[int] = set()  # definitions that a recorded link was said to lead on to

    def run(self, name: str, given: Mapping[str, Any]) -> Result:
        """Do what the model asks; what cannot be done is said to it and is no error of ours."""
        tools: dict[str, Callable[[Mapping[str, Any]], Result]] = {
            "search": self._searching,
            "read": self._reading,
            "symbols": self._finding,
            "links": self._following,
            "add_link": self._adding,
            "finish": self._finishing,
        }
        tool = tools.get(name)
        try:
            if tool is None:
                raise Refused(f"there is no tool {name!r}")
            if not isinstance(given, Mapping):
                raise Refused("the input is not an object")
            result = tool(given)
        except Refused as error:
            return Result(str(error), ok=False)
        except ServiceError as error:
            return Result(error.detail, ok=False)
        return result

    def _look(self, what: str) -> str:
        self.looked.append(what)
        return f"call {len(self.looked)}: {what}"

    # --- looking ---------------------------------------------------------------------------------

    def _searching(self, given: Mapping[str, Any]) -> Result:
        query = _text(given, "query", 300)
        if not _flag(given, "exact"):
            head = self._look(f"search {query!r}")
            blocks = []
            for hit in self._search(query)[:HITS]:
                end = min(hit.end_line, hit.start_line + HIT_LINES - 1)
                try:
                    shown, _ = self._show(hit.path, hit.start_line, end)
                except (ServiceError, Refused):
                    continue
                where = f"{hit.path}:L{hit.start_line}-{hit.end_line}"
                blocks.append(f"### {where}  {hit.name}\n{shown}")
            return Result("\n\n".join([head, *(blocks or ["nothing was found"])]))
        under = _text(given, "under", 300, needed=False)
        head = self._look(f"search for the text {query!r}" + (f" under {under}" if under else ""))
        found, count = self._files.find(query, under, MATCHES)
        lines = [f"{one.path}:L{one.line}| {self._seen_line(one.path, one.line)}" for one in found]
        if count > len(found):
            lines.append(f"... {count - len(found)} more lines; look for something more exact")
        return Result("\n".join([head, *(lines or ["no indexed file holds this text"])]))

    def _seen_line(self, path: str, number: int) -> str:
        line = _cut(self._files.lines(path)[number - 1])
        self.chain.seen.add(path, number, [line])
        return line

    def _show(self, path: str, start: int, end: int) -> tuple[str, int]:
        """The lines with their numbers, counted as seen, and the last one that was shown."""
        lines = self._files.lines(path)
        if start > len(lines):
            raise Refused(f"the file has {len(lines)} lines")
        taken: list[str] = []
        size = 0
        for line in lines[start - 1 : end]:
            size += len(line := _cut(line))
            if taken and size > READ_CHARS:
                break
            taken.append(line)
        self.chain.seen.add(path, start, taken)
        last = start + len(taken) - 1
        width = len(str(last))
        text = "\n".join(f"{number:>{width}}| {line}" for number, line in enumerate(taken, start))
        return text, last

    def _reading(self, given: Mapping[str, Any]) -> Result:
        path = _text(given, "path", 500)
        start = _integer(given, "start")
        end = _integer(given, "end", start + READ_LINES - 1)
        if start < 1 or end < start:
            raise Refused("the lines begin at 1, and the range ends after it starts")
        head = self._look(f"read {path}:L{start}-{end}")
        try:
            shown, last = self._show(path, start, min(end, start + READ_LINES - 1))
        except ServiceError as error:
            alike = self._files.alike(path)
            also = f"; indexed files of that name: {', '.join(alike)}" if alike else ""
            return Result(f"{head}\n{error.detail}{also}", ok=False)
        count = len(self._files.lines(path))
        return Result(f"{head}\n### {path}:L{start}-{last} (of {count} lines)\n{shown}")

    def _place(self, symbol: SymbolInfo) -> str:
        where = f"{symbol.path}:L{symbol.start_line}-{symbol.end_line}"
        return f"{symbol.path}::{symbol.qualname}  [{symbol.kind}]  {where}"

    def _named(self, name: str) -> list[SymbolInfo]:
        """The definitions of a name; those of tests only when there are no others."""
        if self._graph is None:
            return []
        found = find_symbols(self._graph, name)
        return [one for one in found if not one.is_test] or found

    def _finding(self, given: Mapping[str, Any]) -> Result:
        name = _text(given, "name", 300)
        head = self._look(f"definitions of {name}")
        found = self._named(name)
        lines = [self._place(symbol) for symbol in found[:MATCHES]]
        if len(found) > MATCHES:
            lines.append(f"... {len(found) - MATCHES} more")
        return Result("\n".join([head, *(lines or ["no definition has this name"])]))

    def _following(self, given: Mapping[str, Any]) -> Result:
        name = _text(given, "name", 300)
        direction = _text(given, "direction", 10)
        if direction not in ("out", "in"):
            raise Refused("direction is `out` or `in`")
        head = self._look(f"links {direction} of {name}")
        found = self._named(name)
        if not found or self._edges is None:
            return Result(f"{head}\nno definition has this name")
        if len(found) > SAME_NAME:
            places = [self._place(symbol) for symbol in found[:MATCHES]]
            return Result(
                "\n".join([head, "several have this name; ask for one as path::name:", *places])
            )
        blocks = [head]
        for symbol in found:
            way = "leads to" if direction == "out" else "is reached from"
            lines = [f"{self._place(symbol)} {way}:"]
            relations = self._edges.of(symbol, "out" if direction == "out" else "in")
            lines += [f"  {self._relation(one)}" for one in relations[:RELATIONS]]
            if len(relations) > RELATIONS:
                lines.append(f"  ... {len(relations) - RELATIONS} more")
            blocks.append("\n".join(lines if relations else [*lines, "  nothing the graph knows"]))
        return Result("\n".join(blocks))

    def _relation(self, relation: Relation) -> str:
        written = f" `{relation.text}`" if relation.text else ""
        head = f"{relation.certainty}: {relation.kind}{written}"
        if relation.other is None or self._graph is None:
            return head
        row = self._graph.execute(
            "SELECT f.path, s.qualname, s.start_line, s.end_line FROM symbols s"
            " JOIN files f ON f.id = s.file_id WHERE s.id = ?",
            (relation.other,),
        ).fetchone()
        return f"{head} | {row[0]}::{row[1]}  {row[0]}:L{row[2]}-{row[3]}"

    # --- writing down ----------------------------------------------------------------------------

    def _adding(self, given: Mapping[str, Any]) -> Result:
        start = _integer(given, "start")
        link = self.chain.add(
            _layer(given),
            _text(given, "path", 500),
            start,
            _integer(given, "end", start),
            _text(given, "explanation", MAX_TEXT),
            _integer(given, "previous") or None,
            _text(given, "relation", 200, needed=False),
        )
        how = ""
        if link.certainty is not None:
            how = f"; its connection to link {link.previous} is {link.certainty}"
            how += f" ({link.edge})" if link.edge else " in the code, the graph has no edge"
        return Result(f"link {link.id} recorded{how}{self._onward(link)}", link=link)

    def _onward(self, link: TraceLink) -> str:
        """Where the graph goes on from a step on the server, so that it need not be asked: what
        does the work of an endpoint is easily taken for read."""
        if self._edges is None or link.layer not in ONWARD:
            return ""
        known = self.chain.symbols()
        found = []
        for symbol in self.chain.symbols(link.id):
            for relation in self._edges.onward(symbol):
                if relation.other in known or relation.other in self._told:
                    continue
                self._told.add(relation.other or 0)
                found.append(f"  {self._relation(relation)}")
        if not found:
            return ""
        return "\n".join(["; it leads on to:", *found[:ONWARD_LINES]])

    def _finishing(self, given: Mapping[str, Any]) -> Result:
        summary = _text(given, "summary", 2_000)
        listed = given.get("missing") or []
        if not isinstance(listed, list):
            raise Refused("missing is a list")
        missing = []
        for item in listed[: len(LAYERS) * 2]:
            if not isinstance(item, Mapping):
                raise Refused("each missing step is an object")
            numbers = item.get("looked_in")
            looked = [
                self.looked[number - 1]
                for number in dict.fromkeys(numbers if isinstance(numbers, list) else [])
                if type(number) is int and 1 <= number <= len(self.looked)
            ]
            if not looked:
                raise Refused(
                    "a step is missing only when it was looked for: look for it now with a tool, "
                    "do not just leave it out, and give the numbers of those calls in looked_in"
                )
            missing.append(Missing(_layer(item), _text(item, "what", MAX_TEXT), tuple(looked)))
        self.chain.finish(summary, missing)
        return Result("the trace is finished", finished=True)


# --- what the model gives ------------------------------------------------------------------------


PROSE = ("explanation", "relation", "summary", "what")  # one line each


def _text(given: Mapping[str, Any], name: str, most: int, *, needed: bool = True) -> str:
    value = given.get(name)
    if value is None and not needed:
        return ""
    if not isinstance(value, str) or (needed and not value.strip()):
        raise Refused(f"{name} is missing or no text")
    if len(value) > most:
        raise Refused(f"{name} has more than {most} characters")
    return " ".join(value.split()) if name in PROSE else value.strip()


def _integer(given: Mapping[str, Any], name: str, default: int | None = None) -> int:
    value = given.get(name)
    if value is None and default is not None:
        return default
    if type(value) is not int or abs(value) > 10_000_000:
        raise Refused(f"{name} is missing or no whole number")
    return value


def _flag(given: Mapping[str, Any], name: str) -> bool:
    value = given.get(name, False)
    if not isinstance(value, bool):
        raise Refused(f"{name} is true or false")
    return value


def _layer(given: Mapping[str, Any]) -> Layer:
    value = given.get("layer")
    if value not in LAYERS:
        raise Refused(f"layer is one of {', '.join(LAYERS)}")
    return Layer(value)


def _cut(line: str) -> str:
    return line if len(line) <= LINE_CHARS else line[:LINE_CHARS] + " ..."
