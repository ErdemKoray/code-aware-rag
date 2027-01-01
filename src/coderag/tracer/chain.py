"""The chain a trace finds: its links, each with its place, and what could not be found.

A link names lines the model has seen, or it is refused: the lines go through the check that every
citation of an answer goes through (`generate.citations`). How sure the connection to the previous
link is, is not the model's to say; the program looks it up in the graph (`edges`). Of what was
not found the program writes where it was looked for, from its own record of the tool calls.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from coderag.context.chain import Layer
from coderag.context.pack import Part
from coderag.generate.citations import Citation, check_citation, check_citations, invalid
from coderag.tracer.edges import Certainty, Direction, Edges, Relation

MAX_LINKS = 20
MAX_LINES = 120  # of one link: a whole file shows nothing
MAX_TEXT = 600

_BACKWARDS = {
    "calls": "is called by",
    "may call": "may be called by",
    "depends on": "is a dependency of",
    "sends a request to": "answers the request of",
    "uses the data of": "holds the data of",
    "extends": "is extended by",
    "is provided by": "provides",
    "shows": "is shown by",
}


class Refused(Exception):
    """What the model asked for cannot be done; the message is for the model."""


class Seen:
    """Every line the model was shown, as the blocks a citation is checked against."""

    def __init__(self, parts: Sequence[Part] = ()) -> None:
        self._files: dict[str, dict[int, str]] = {}
        self.start = tuple(parts)
        for part in parts:
            self.add(part.path, part.start_line, part.text.split("\n"))

    def add(self, path: str, start: int, lines: Sequence[str]) -> None:
        held = self._files.setdefault(path, {})
        for number, line in enumerate(lines, start=start):
            held.setdefault(number, line)

    def parts(self, paths: Collection[str] | None = None) -> list[Part]:
        """The blocks in the order of the paths; lines that touch are one block."""
        found = []
        for path in sorted(self._files if paths is None else paths):
            held = self._files.get(path, {})
            run: list[int] = []
            for number in [*sorted(held), None]:
                if run and (number is None or number != run[-1] + 1):
                    text = "\n".join(held[one] for one in run)
                    found.append(Part(path, run[0], run[-1], text, (), (), 0, ()))
                    run = []
                if number is not None:
                    run.append(number)
        return found

    def holds(self, path: str, start: int, end: int) -> bool:
        """Whether at least half of these lines were shown."""
        held = self._files.get(path, {})
        return 2 * sum(number in held for number in range(start, end + 1)) >= end - start + 1


@dataclass(frozen=True, slots=True)
class TraceLink:
    id: int  # from 1, in the order they were recorded; the number of a withdrawn one stays empty
    layer: Layer
    path: str
    start_line: int
    end_line: int
    explanation: str
    previous: int | None  # the link this one follows; None where a chain begins
    relation: str  # how it hangs together with the previous one, in the model's words
    certainty: Certainty | None  # of that connection; None where a chain begins
    edge: str | None = None  # the edge of the graph behind it, when there is one
    rules: str = ""  # what stops the step, what happens then, what is stored together

    @property
    def citation(self) -> str:
        return f"{self.path}:L{self.start_line}-{self.end_line}"


@dataclass(frozen=True, slots=True)
class Withdrawn:
    """A link that the model took back."""

    id: int


@dataclass(frozen=True, slots=True)
class Missing:
    layer: Layer
    what: str
    looked: tuple[str, ...]  # the searches, as the program recorded them


@dataclass(slots=True)
class Chain:
    seen: Seen
    edges: Edges | None  # None for a repository without a graph
    links: list[TraceLink] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    open: list[str] = field(default_factory=list)  # what the graph has and nobody followed up
    summary: str = ""
    refused: int = 0  # links whose lines could not be checked, each time one was given
    changed: int = 0
    withdrawn: int = 0
    _given: int = 0  # the last number
    _symbols: dict[int, list[int]] = field(default_factory=dict)

    def add(
        self,
        layer: Layer,
        path: str,
        start: int,
        end: int,
        explanation: str,
        previous: int | None,
        relation: str,
        rules: str = "",
    ) -> TraceLink:
        if len(self.links) >= MAX_LINKS:
            raise Refused(f"a chain has at most {MAX_LINKS} links; call finish")
        number = self._given + 1
        made = TraceLink(number, layer, path, start, end, explanation, previous, relation, None)
        link, symbols = self._checked(replace(made, rules=rules))
        self._given = link.id
        self.links.append(link)
        self._symbols[link.id] = symbols
        return link

    def change(self, number: int, **given: Any) -> list[TraceLink]:
        """Give a link other values; it, and the links behind it whose connection is another now.
        What is refused leaves the link as it was."""
        link, symbols = self._checked(replace(self.link(number), **given))
        self._symbols[number] = symbols
        self._put(link)
        self.changed += 1
        return [link, *self._tied_again(number)]

    def withdraw(self, number: int) -> list[TraceLink]:
        """Take a link back. What followed it follows the one before it."""
        gone = self.link(number)
        self.links.remove(gone)
        del self._symbols[number]
        behind = [one for one in self.links if one.previous == number]
        for one in behind:
            self._put(self._tied(replace(one, previous=gone.previous, relation="")))
        self.withdrawn += 1
        return [self.link(one.id) for one in behind]

    def link(self, number: int) -> TraceLink:
        found = next((one for one in self.links if one.id == number), None)
        if found is None:
            raise Refused(f"there is no link {number}")
        return found

    def _put(self, link: TraceLink) -> None:
        self.links[[one.id for one in self.links].index(link.id)] = link

    def _tied(self, link: TraceLink) -> TraceLink:
        """The link with what the graph knows of its connection."""
        certainty, edge = None, None
        if link.previous is not None:
            certainty, edge = self._connection(link.previous, self._symbols[link.id])
        return replace(link, certainty=certainty, edge=edge)

    def _tied_again(self, number: int) -> list[TraceLink]:
        """The links behind one that has changed, when that changes their connection."""
        other = []
        for one in [one for one in self.links if one.previous == number]:
            if (now := self._tied(one)) != one:
                self._put(now)
                other.append(now)
        return other

    def _checked(self, link: TraceLink) -> tuple[TraceLink, list[int]]:
        """A link as it may be recorded, and the definitions it shows; `Refused` otherwise."""
        path, start, end, previous = link.path, link.start_line, link.end_line, link.previous
        if previous is not None and previous not in {one.id for one in self.links}:
            raise Refused(f"there is no link {previous} to follow")
        before = previous
        while before is not None:  # a chain that leads back to the link would have no beginning
            if before == link.id:
                raise Refused(f"link {previous} already follows link {link.id}")
            before = self.link(before).previous
        if end - start + 1 > MAX_LINES:
            raise Refused(f"a link names at most {MAX_LINES} lines: those that show the step")
        if any(
            (one.path, one.start_line, one.end_line) == (path, start, end)
            for one in self.links
            if one.id != link.id
        ):
            raise Refused("these lines are a link already")
        cited = Citation(f"{path}:L{start}-{end}", path, start, end, 0)
        checked = check_citation(cited, self.seen.parts([path]))
        if not checked.valid:
            self.refused += 1
            raise Refused(f"not recorded, {checked.reason}: read the lines first")
        self._check_text(link.explanation)
        self._check_text(link.rules)
        certainty, edge = None, None
        symbols = self.edges.at(path, start, end) if self.edges is not None else []
        if previous is not None:
            certainty, edge = self._connection(previous, symbols)
        return replace(link, certainty=certainty, edge=edge), symbols

    def symbols(self, link: int | None = None) -> list[int]:
        """The definitions that a link shows, or that all of them show."""
        if link is not None:
            return self._symbols[link]
        return [symbol for shown in self._symbols.values() for symbol in shown]

    def _connection(self, previous: int, symbols: list[int]) -> tuple[Certainty, str | None]:
        if self.edges is None:
            return Certainty.READ, None
        before = self._symbols[previous]
        if (shared := set(before) & set(symbols)) and shared == set(before) | set(symbols):
            return Certainty.CERTAIN, "the same definition"
        found = self.edges.between(before, symbols)
        if found is None:
            return Certainty.READ, None
        return found[0].certainty, said(*found)

    def _check_text(self, text: str) -> None:
        """A citation inside a text must hold like any other."""
        wrong = invalid(check_citations(text, self.seen.parts()))
        if wrong:
            raise Refused(f"{wrong[0].citation.text} in the text: {wrong[0].reason}")

    def finish(self, summary: str, missing: Sequence[Missing], left: Sequence[str] = ()) -> None:
        self._check_text(summary)
        for item in missing:
            self._check_text(item.what)
        self.summary = summary
        self.missing = list(missing)
        self.open = list(left)


def said(relation: Relation, direction: Direction) -> str:
    """The edge, said from the previous link to the next one."""
    kind = relation.kind if direction == "out" else _BACKWARDS[relation.kind]
    return f"{kind}: {relation.text}" if relation.text else kind
