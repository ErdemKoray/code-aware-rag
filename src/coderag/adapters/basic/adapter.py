"""The readers of languages without an adapter: `basic-typescript`, `basic-go`, ... (S26)

`read` cuts a file at its definitions (`adapters.basic.chunks`) and lists the calls and the bases as
they are written. `link` ties them by name alone: no imports and no types are followed. A name leads
to a definition of the same file if there is exactly one, else to the only one of the language; with
several candidates it stays open, and the graph shows them as such. So does a method called on an
object: its type is not known, and in a real repository about half of the methods that had the only
such name were not the one called (`fmt.Errorf`, `ctx.Done`).

An adapter written for a language takes its files before these readers see them
(`coderag.adapters.registry`).
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import PurePosixPath

from tree_sitter import Node, Parser

from coderag.adapters.basic.chunks import Definition, FileUnits, simple_name, text_of, walk
from coderag.adapters.basic.languages import SPECS, Grammar, Spec, grammar_of
from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.adapters.records import (
    MODULE,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
    symbol_id,
)
from coderag.chunking.model import Chunk
from coderag.parsing.python import capture, line_range, matches

_TYPE_KINDS = (SymbolKind.CLASS, SymbolKind.INTERFACE, SymbolKind.STRUCT, SymbolKind.ENUM)
_DOTTED = re.compile(r"[\w$#@?!~]+(?:\.[\w$#@?!~]+)*")
_MAX_CALLEE = 120

# What a reading says about a call (`Reference.hint`).
BARE = "bare"  # f()
MEMBER = "member"  # a.b.f()
CHAINED = "chained"  # a().f(), a[0].f()
NEW = "new"  # new T()
LOCAL = "local"  # f(), where f is a parameter or a variable of the function
VARIABLE = "variable"  # $f()
OWN = "own"  # p.f() in Go, where p is the receiver of the method


@dataclass(frozen=True, slots=True)
class BasicFile:
    """A file as the basic reader parsed it, for an adapter that builds on it."""

    root: Node
    definitions: tuple[Definition, ...]  # those that are symbols: the symbols after the first
    reading: FileReading


class BasicAdapter:
    # The adapter for TypeScript has its chunks from here: raise its version with this one.
    version = 1
    contract = "1.1"
    extractors: tuple[Extractor, ...] = ()

    def __init__(self, spec: Spec) -> None:
        self.spec = spec
        self.language = spec.language
        self.name = f"basic-{spec.language}"
        self.grammars = (spec.package,)

    def claims(self, path: str) -> bool:
        return PurePosixPath(path).suffix.lower() in self.spec.suffixes

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        return self.parse(source, path, options).reading

    def parse(self, source: bytes, path: str, options: ReadOptions) -> BasicFile:
        suffix = PurePosixPath(path).suffix.lower()
        grammar = grammar_of(SPECS.index(self.spec), self.spec.suffixes[suffix])
        root = Parser(grammar.language).parse(source).root_node
        units = FileUnits(source, path, root, self.spec, grammar, options.max_chunk_bytes)
        definitions = [d for d in walk(units.definitions) if not d.is_impl]
        symbols = _symbols(path, source, definitions)
        receivers = _receivers(definitions, symbols[1:])
        names = _Names(self.spec, grammar, root, symbols, receivers)
        references = names.references(units.definitions)
        reading = FileReading(
            path=path,
            adapter=self.name,
            chunks=_with_calls(units.chunks, references),
            symbols=symbols,
            references=references,
        )
        return BasicFile(root, tuple(definitions), reading)

    def link(self, project: Project) -> Links:
        readings = sorted(project.readings, key=lambda reading: reading.path)
        names = _Project(self.spec, readings)
        return Links(
            references=tuple(
                names.resolved(reading.path, reference)
                for reading in readings
                for reference in reading.references
            )
        )


BASIC: tuple[BasicAdapter, ...] = tuple(BasicAdapter(spec) for spec in SPECS)


# --- symbols --------------------------------------------------------------------------------------


def _symbols(path: str, source: bytes, definitions: Sequence[Definition]) -> tuple[Symbol, ...]:
    made = [
        Symbol(
            id=symbol_id(path, MODULE),
            path=path,
            qualname=MODULE,
            kind=SymbolKind.MODULE,
            start_line=1,
            end_line=source.count(b"\n") + 1,
        )
    ]
    seen: dict[str, int] = defaultdict(int)
    for definition in definitions:
        seen[definition.qualname] += 1
        made.append(
            Symbol(
                id=symbol_id(path, definition.qualname, seen[definition.qualname]),
                path=path,
                qualname=definition.qualname,
                kind=definition.kind,
                start_line=definition.first_line,
                end_line=definition.last_line,
                signature=definition.signature,
                docstring=definition.docstring,
                decorators=definition.decorators,
                chunk_id=definition.chunk_id,
            )
        )
    return tuple(made)


def _receivers(definitions: Sequence[Definition], symbols: Sequence[Symbol]) -> dict[str, str]:
    """What the methods of Go call the object they are called on, by the id of the method."""
    found = {}
    for definition, symbol in zip(definitions, symbols, strict=True):
        held = definition.node.child_by_field_name("receiver")
        if held is not None and held.type == "parameter_list" and held.named_children:
            name = held.named_children[0].child_by_field_name("name")
            if name is not None:
                found[symbol.id] = text_of(name)
    return found


def _with_calls(chunks: Sequence[Chunk], references: Sequence[Reference]) -> tuple[Chunk, ...]:
    """The chunks with the names of what is called on their lines."""
    calls = [r for r in references if r.kind is ReferenceKind.CALL]
    by_line: dict[int, list[str]] = defaultdict(list)
    for call in calls:
        by_line[call.line].append(call.text)
    return tuple(
        replace(chunk, calls=tuple(dict.fromkeys(found)))
        if (
            found := [
                text
                for line in range(chunk.start_line, chunk.end_line + 1)
                for text in by_line.get(line, ())
            ]
        )
        else chunk
        for chunk in chunks
    )


# --- names as they are written --------------------------------------------------------------------


def written(node: Node) -> str:
    """A name on one line, with "." for whatever the language puts between its parts."""
    text = "".join(text_of(node).split())
    previous = None
    while previous != text:  # type arguments, which can hold others
        previous, text = text, re.sub(r"(?<=[\w>])(?:::)?<[^<>()]*>", "", text)
    return re.sub(r"\?->|->|::|\?\.|!\.|\\", ".", text).strip(".").replace("$", "")


class _Names:
    """The calls and the bases of a file, each with the symbol it is written in."""

    def __init__(
        self,
        spec: Spec,
        grammar: Grammar,
        root: Node,
        symbols: Sequence[Symbol],
        receivers: Mapping[str, str],
    ) -> None:
        self._spec = spec
        self._receivers = receivers
        self._grammar = grammar
        self._root = root
        self._symbols = symbols
        # Symbols lie inside each other or apart, so the last one that begins above a line and
        # does not end before it is the innermost.
        self._owner_of_line: list[Symbol] = [symbols[0]] * (symbols[0].end_line + 1)
        for symbol in symbols[1:]:
            for line in range(symbol.start_line, symbol.end_line + 1):
                self._owner_of_line[line] = symbol

    def _owner(self, node: Node) -> Symbol:
        return self._owner_of_line[line_range(node)[0]]

    @cached_property
    def _locals(self) -> dict[str, set[str]]:
        found: dict[str, set[str]] = defaultdict(set)
        if self._grammar.locals is not None:
            for node in capture(self._grammar.locals, self._root).get("local", ()):
                owner = self._owner(node)
                name = text_of(node)
                if name != owner.name and owner.kind is not SymbolKind.MODULE:
                    found[owner.id].add(name)
        return found

    def references(self, definitions: Sequence[Definition]) -> tuple[Reference, ...]:
        return (*self._calls(), *self._bases(definitions))

    def _calls(self) -> list[Reference]:
        made: dict[tuple[str, str], Reference] = {}
        found: list[tuple[Node, str, str]] = []
        for captured in matches(self._grammar.calls, self._root):
            if "callee" in captured:
                node = captured["callee"][0]
                found.append((node, *self._callee(node)))
            elif "method" in captured:
                receiver, method = captured["receiver"][0], captured["method"][0]
                before, after = written(receiver), written(method)
                hint = MEMBER if _DOTTED.fullmatch(before) else CHAINED
                if self._spec.language == "ruby" and after == "new":
                    found.append((method, before, NEW))
                else:
                    found.append((method, f"{before}.{after}", hint))
            elif "new" in captured:
                found.append((captured["new"][0], written(captured["new"][0]), NEW))
            elif "element" in captured:  # <Card />; a lower case name is a tag of HTML
                name = written(captured["element"][0])
                if name[:1].isupper():
                    found.append(
                        (captured["element"][0], name, BARE if "." not in name else MEMBER)
                    )
        found.sort(key=lambda item: item[0].start_byte)
        for node, text, hint in found:
            if len(text) > _MAX_CALLEE:
                text = f"(...).{text.rsplit('.', 1)[-1]}"[:_MAX_CALLEE]
            if not text:
                continue
            owner = self._owner(node)
            if hint == BARE and text in self._locals[owner.id]:
                hint = LOCAL
            if hint == MEMBER and text.rpartition(".")[0] == self._receivers.get(owner.id):
                hint = OWN
            made.setdefault(
                (owner.id, text),
                Reference(
                    kind=ReferenceKind.CALL,
                    owner=owner.id,
                    ref=Ref(text),
                    line=line_range(node)[0],
                    text=text,
                    hint=hint,
                ),
            )
        return list(made.values())

    def _callee(self, node: Node) -> tuple[str, str]:
        text = written(node)
        if text_of(node).startswith("$"):
            return text, VARIABLE
        if _DOTTED.fullmatch(text) is None:
            return text, CHAINED
        if node.type == "member_binding_expression":  # C#: a?.B()
            return text, CHAINED
        return text, MEMBER if "." in text else BARE

    def _bases(self, definitions: Sequence[Definition]) -> list[Reference]:
        found: list[tuple[Symbol, Node]] = []
        if self._grammar.bases is not None:
            for node in capture(self._grammar.bases, self._root).get("base", ()):
                owner = self._owner(node)
                if owner.kind in _TYPE_KINDS and node.type != "argument_list":
                    found.append((owner, node))
        types = {s.qualname: s for s in reversed(self._symbols) if s.kind in _TYPE_KINDS}
        for definition in walk(list(definitions)):  # Rust: impl Trait for Type
            trait = definition.node.child_by_field_name("trait") if definition.is_impl else None
            if trait is not None and definition.qualname in types:
                found.append((types[definition.qualname], trait))
        position: dict[str, int] = defaultdict(int)
        made = []
        for owner, node in found:
            made.append(
                Reference(
                    kind=ReferenceKind.BASE,
                    owner=owner.id,
                    ref=Ref(simple_name(text_of(node))),
                    line=owner.start_line,
                    text=" ".join(text_of(node).split())[:_MAX_CALLEE],
                    position=position[owner.id],
                )
            )
            position[owner.id] += 1
        return made


# --- names tied to definitions --------------------------------------------------------------------


class _Project:
    """The definitions of the files of one language, by name."""

    def __init__(self, spec: Spec, readings: Iterable[FileReading]) -> None:
        self._spec = spec
        self._symbols: dict[str, Symbol] = {}
        self._functions: dict[str, list[Symbol]] = defaultdict(list)
        self._methods: dict[str, list[Symbol]] = defaultdict(list)
        self._types: dict[str, list[Symbol]] = defaultdict(list)
        for reading in readings:
            for symbol in reading.symbols:
                self._symbols[symbol.id] = symbol
                if symbol.kind is SymbolKind.FUNCTION:
                    self._functions[symbol.name].append(symbol)
                elif symbol.kind is SymbolKind.METHOD:
                    self._methods[symbol.name].append(symbol)
                elif symbol.kind in _TYPE_KINDS:
                    self._types[symbol.name].append(symbol)

    def resolved(self, path: str, reference: Reference) -> Reference:
        if reference.kind is ReferenceKind.BASE:
            found = self._only(self._types.get(reference.ref.name, ()), path)
            why = "unknown"
        else:
            found, why = self._call(path, reference)
        ref = reference.ref
        if found is None:
            return replace(reference, ref=replace(ref, resolution=why))
        return replace(reference, ref=replace(ref, resolution="symbol", target=found.id))

    def _only(self, candidates: Sequence[Symbol], path: str) -> Symbol | None:
        """The one definition that can be meant: of this file, else of the language."""
        here = [symbol for symbol in candidates if symbol.path == path]
        chosen = here or list(candidates)
        # Overloads and partial types are one name: the first stands for all.
        if len({(symbol.path, symbol.qualname) for symbol in chosen}) != 1:
            return None
        return chosen[0]

    def _own_method(self, owner: Symbol, name: str) -> Symbol | None:
        """A method of the type the code is in."""
        if owner.kind in _TYPE_KINDS:
            around = owner.qualname
        else:
            around = owner.qualname.rpartition(".")[0]
        if not around:
            return None
        candidates = [
            symbol
            for symbol in self._methods.get(name, ())
            if symbol.qualname.rpartition(".")[0] == around
        ]
        return self._only(candidates, owner.path)

    def _call(self, path: str, reference: Reference) -> tuple[Symbol | None, str]:
        owner, text, hint = self._symbols[reference.owner], reference.ref.name, reference.hint
        receiver, _, name = text.rpartition(".")
        if hint == NEW:
            return self._only(self._types.get(name, ()), path), "unknown"
        if hint in (LOCAL, VARIABLE):
            return None, hint
        if hint == BARE:
            own = self._own_method(owner, name) if self._spec.implicit_this else None
            return own or self._only(self._functions.get(name, ()), path), "unknown"
        if hint == OWN:
            return self._own_method(owner, name), "self"
        if hint == MEMBER:
            if receiver in self._spec.own:
                return self._own_method(owner, name), "self"
            if receiver in self._spec.parent:
                return None, "super"
            qualifier = receiver.rpartition(".")[2]
            if qualifier in self._types:  # Type.method(), Type::method()
                candidates = [
                    symbol
                    for symbol in self._methods.get(name, ())
                    if symbol.qualname.rpartition(".")[0].rpartition(".")[2] == qualifier
                ]
                return self._only(candidates, path), "unknown"
            inside = [  # package.function(), module::function()
                symbol
                for symbol in self._functions.get(name, ())
                if qualifier in _module_names(symbol.path)
            ]
            if inside:
                return self._only(inside, path), "unknown"
        return None, "chained" if hint == CHAINED else "instance"


def _module_names(path: str) -> tuple[str, str]:
    """What code elsewhere can call the file: its own name and that of its folder."""
    file = PurePosixPath(path)
    return file.stem, file.parent.name
