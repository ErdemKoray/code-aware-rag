"""The tools of the tracer: four to look with, four to write down what was found. None can write to
the disk, run anything or reach the network, and what they show is counted as seen.

What a tool is given comes from a model that has read the code of a repository, so nothing in it is
trusted: every value is checked here, and a path is only ever looked up in the index.
"""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coderag.context.chain import Layer, has_chain
from coderag.graph.query import SymbolInfo, find_symbols
from coderag.service.errors import ServiceError
from coderag.tracer.chain import MAX_TEXT, Chain, Missing, Refused, TraceLink, Withdrawn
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
OPEN = 8  # open points that are shown before the end
OPEN_LINES = 40  # of the code of one of them
NEEDED = (Layer.SCREEN, Layer.REQUEST, Layer.ENDPOINT, Layer.DATA)  # a flow passes through these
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
NOTING = ("add_link", "change_link", "withdraw_link")
_LINK = {
    "layer": _LAYER,
    "path": _string("The file, exactly as it was shown."),
    "start": _number("The first line of the step."),
    "end": _number("The last line: the smallest range that shows the step."),
    "explanation": _string("What happens here, in one sentence."),
    "rules": _string(
        "What the explanation does not say yet, in one or two short sentences: what is checked "
        "and with which values; what stops the step and what the caller or the user gets then, "
        "also when two failures look the same on purpose; what is stored together or not at all. "
        "Leave it out when the lines show nothing of the kind."
    ),
    "previous": _number("The number of the link that leads to this step; 0 where a chain begins."),
    "relation": _string("How the previous step leads here, in a few words."),
}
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
        **_LINK,
    ),
    _tool(
        "change_link",
        "Correct a link as soon as you see that something in it is wrong or missing. Give its "
        "number and only what changes; the rest stays. The lines are checked like those of a new "
        "link.",
        ["number"],
        number=_number("The number of the link."),
        **_LINK,
    ),
    _tool(
        "withdraw_link",
        "Take back a link that is no step of this flow. The links that followed it follow the one "
        "before it; the other numbers stay.",
        ["number"],
        number=_number("The number of the link."),
    ),
    _tool(
        "finish",
        "End the trace, when the chain is complete or what is missing cannot be found.",
        ["summary"],
        summary=_string("The answer in at most 80 words, without citations."),
        no_step={
            "type": "array",
            "items": {"type": "integer"},
            "description": "Only after you were shown open points: the numbers of those that are "
            "no step of this flow.",
        },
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
    changed: tuple[TraceLink, ...] = ()  # links that are not as they were
    withdrawn: Withdrawn | None = None
    finished: bool = False


@dataclass(frozen=True, slots=True)
class OpenPoint:
    """Something the program knows of and the chain does not answer."""

    key: tuple[str, str]  # the same point has the same key when it is looked for again
    text: str
    place: tuple[str, int, int] | None = None  # of code that was not read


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
        self._edges: Edges | None = chain.edges
        self._search = search
        self.chain = chain
        self.looked: list[str] = []  # every call that looked for something; its number is the place
        self._told: set[int] = set()  # definitions that a recorded link was said to lead on to
        self._points: list[OpenPoint] | None = None  # as they were shown; None: not yet
        # A repository whose graph has no front end that asks a server has not all of the layers.
        self._whole_flow = graph is None or has_chain(graph)
        self.last = False  # no reply comes after this one, so nothing can be asked back

    def run(self, name: str, given: Mapping[str, Any]) -> Result:
        """Do what the model asks; what cannot be done is said to it and is no error of ours."""
        tools: dict[str, Callable[[Mapping[str, Any]], Result]] = {
            "search": self._searching,
            "read": self._reading,
            "symbols": self._finding,
            "links": self._following,
            "add_link": self._adding,
            "change_link": self._changing,
            "withdraw_link": self._withdrawing,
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
            _text(given, "rules", MAX_TEXT, needed=False),
        )
        return Result(f"link {link.id} recorded{self._tie(link)}{self._onward(link)}", link=link)

    def _tie(self, link: TraceLink) -> str:
        how = ""
        if link.certainty is not None:
            how = f"; its connection to link {link.previous} is {link.certainty}"
            how += f" ({link.edge})" if link.edge else " in the code, the graph has no edge"
        return how

    def _changing(self, given: Mapping[str, Any]) -> Result:
        number = _integer(given, "number")
        new: dict[str, Any] = {}
        if given.get("layer") is not None:
            new["layer"] = _layer(given)
        for name, most in (("path", 500), ("explanation", MAX_TEXT)):
            if given.get(name) is not None:
                new[name] = _text(given, name, most)
        for name, most in (("relation", 200), ("rules", MAX_TEXT)):
            if given.get(name) is not None:  # an empty text takes the old one away
                new[name] = _text(given, name, most, needed=False)
        for name, field in (("start", "start_line"), ("end", "end_line")):
            if given.get(name) is not None:
                new[field] = _integer(given, name)
        if given.get("previous") is not None:
            new["previous"] = _integer(given, "previous") or None
        if not new:
            raise Refused("nothing to change was given")
        link, *behind = self.chain.change(number, **new)
        also = f"; also tied anew: {_numbers(behind)}" if behind else ""
        return Result(
            f"link {number} changed{self._tie(link)}{also}{self._onward(link)}",
            changed=(link, *behind),
        )

    def _withdrawing(self, given: Mapping[str, Any]) -> Result:
        number = _integer(given, "number")
        before = self.chain.link(number).previous
        behind = self.chain.withdraw(number)
        now = ""
        if behind:
            where = f"follows link {before}" if before is not None else "follows nothing"
            now = f"; what came behind it, {_numbers(behind)}, now {where}"
        return Result(
            f"link {number} withdrawn{now}", changed=tuple(behind), withdrawn=Withdrawn(number)
        )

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

    def _open_points(self, missing: Sequence[Missing]) -> list[OpenPoint]:
        """What the program can see of a chain that is not whole: where the graph goes on and
        nobody has read, links that follow nothing, and, for an application with a front end, layers
        without a link."""
        found: dict[tuple[str, str], OpenPoint] = {}
        known = set(self.chain.symbols())
        links = self.chain.links
        for link in links if self._edges is not None else []:
            if link.layer not in (Layer.REQUEST, *ONWARD):
                continue
            for symbol in self.chain.symbols(link.id):
                for relation in self._edges.unread(symbol, asks=link.layer is Layer.REQUEST):
                    place = self._definition(relation.other)
                    if relation.other in known or place is None or self.chain.seen.holds(*place):
                        continue
                    key = ("unread", str(relation.other))
                    text = f"link {link.id} leads on to code that was not read: "
                    found.setdefault(key, OpenPoint(key, text + self._relation(relation), place))
        for link in [one for one in links if one.previous is None][1:]:
            key = ("root", str(link.id))
            text = f"link {link.id} ({link.citation}) follows no other link"
            found[key] = OpenPoint(key, text)
        there = {one.layer for one in links} | {one.layer for one in missing}
        for layer in NEEDED if links and self._whole_flow else ():
            if layer not in there:
                key = ("layer", layer.value)
                found[key] = OpenPoint(key, f"no link is on the layer {layer.value}")
        return list(found.values())

    def _definition(self, symbol: int | None) -> tuple[str, int, int] | None:
        if self._graph is None:
            return None
        return self._graph.execute(
            "SELECT f.path, s.start_line, s.end_line FROM symbols s"
            " JOIN files f ON f.id = s.file_id WHERE s.id = ?",
            (symbol,),
        ).fetchone()

    def _code(self, path: str, start: int, end: int) -> str:
        """The beginning of a definition, which counts as seen: nobody can say that code is no
        step of the flow without having looked at it."""
        try:
            shown, last = self._show(path, start, min(end, start + OPEN_LINES - 1))
        except (ServiceError, Refused):
            return ""
        return shown if last == end else f"{shown}\n... up to line {end}; read on if it matters"

    def _left_open(self, given: Mapping[str, Any], missing: Sequence[Missing]) -> list[str]:
        """The open points nobody answered. The first time there are any the trace does not end:
        they are shown, and the model follows them up or says that they are no step."""
        points = self._open_points(missing)
        if self._points is None:
            if self.last:
                return [point.text for point in points]
            if not points:
                return []
            self._points = points[:OPEN]
            lines = []
            for number, point in enumerate(self._points, 1):
                lines.append(f"{number}. {point.text}")
                if point.place is not None:
                    lines.append(self._code(*point.place))
            raise Refused("\n".join([_ASK_OPEN, *lines]))
        numbers = given.get("no_step")
        aside = set(numbers) if isinstance(numbers, list) else set()
        still = {point.key for point in points}
        return [
            point.text
            for number, point in enumerate(self._points, 1)
            if point.key in still and number not in aside
        ]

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
        self.chain.finish(summary, missing, self._left_open(given, missing))
        return Result("the trace is finished", finished=True)


# --- what the model gives ------------------------------------------------------------------------


PROSE = ("explanation", "rules", "relation", "summary", "what")  # one line each
_ASK_OPEN = (
    "not finished yet. These points are open. Record each that is a step of this flow; what was "
    "not read is shown here. Tie a link that follows nothing with change_link when another one "
    "leads to it. Then call finish again, with the numbers of those that are no step of this flow "
    "in no_step:"
)


def _numbers(links: Sequence[TraceLink]) -> str:
    return "link " + ", ".join(str(link.id) for link in links)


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
