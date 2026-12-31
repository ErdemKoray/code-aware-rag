"""Tie the names of a C# project unit to what they mean (S29).

A call through an interface leads to the method of the interface, which is what the code says. The
methods that can really run are its candidates: those of the classes the container is given for the
interface, or, when nothing is registered, of the classes that implement it.
"""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property

from coderag.adapters.contract import Extractor, FileReading, Links, Project
from coderag.adapters.csharp.evaluate import Called, Evaluator
from coderag.adapters.csharp.model import CSharpNotes, New, Site, TypeRef
from coderag.adapters.csharp.projects import Assemblies
from coderag.adapters.csharp.types import At, Definition, Method, MethodKey, Type, Types
from coderag.adapters.records import (
    MODULE,
    Fact,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    number_facts,
)

NAME = "csharp"  # of the adapter, and of its notes in a reading
_MEDIATORS = frozenset({"IMediator", "Mediator", "ISender", "IPublisher"})
_MEDIATED = frozenset({"Send", "Publish", "SendAsync", "PublishAsync", "CreateStream"})
_HANDLES = ("Handle", "HandleAsync")


@dataclass(frozen=True, slots=True)
class Supply:
    """A class the container builds for a type."""

    key: Type
    provider: Type | None
    assembly: str | None
    is_test: bool


@dataclass(frozen=True, slots=True)
class Running:
    """The methods a call can run, the declared one apart, and how they were found."""

    methods: tuple[Method, ...] = ()
    through: str | None = None


class CSharpLinker:
    """The `Linker` the extractors get."""

    def __init__(self, project: Project) -> None:
        self.readings: Sequence[FileReading] = sorted(project.readings, key=lambda r: r.path)
        self.notes: dict[str, CSharpNotes] = {r.path: r.notes[NAME] for r in self.readings}
        self.assemblies = Assemblies(project.configs)
        self.types = Types(self.notes, self.assemblies)
        self.evaluator = Evaluator(self.types)
        self.facts: Sequence[Fact] = ()
        self.supplies: list[Supply] = []  # filled by the extractor of the container
        self._symbols: dict[str, Symbol] = {}
        self._named: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        for reading in self.readings:
            for symbol in reading.symbols:
                self._symbols[symbol.id] = symbol
                self._named[symbol.path, symbol.qualname].append(symbol)
        self._running: dict[tuple[Method, Type, bool], Running] = {}

    # --- what the contract asks for --------------------------------------------------------------

    def named(self, path: str, qualname: str) -> Sequence[Symbol]:
        return self._named.get((path, qualname), ())

    def symbol(self, symbol_id: str) -> Symbol:
        return self._symbols[symbol_id]

    def resolve(self, path: str, scope: str | None, name: str) -> Ref:
        ids = {symbol.id for symbol in self.named(path, scope or MODULE)}
        notes = self.notes[path]
        held = [
            one.scope for one in (*notes.methods, *notes.types) if one.own and one.symbol in ids
        ]
        found = self.types.resolve(TypeRef(name), At(path, held[0] if held else 0))
        return self.type_ref(found, name)

    # --- types and methods as references ---------------------------------------------------------

    def type_ref(self, of: Type | None, name: str) -> Ref:
        """Where a type leads that is written as `name`."""
        definition = self.types.definition(of)
        if definition is not None:
            return Ref(name, "symbol", definition.symbol)
        if of is None or of.name == "?":
            return Ref(name, "unknown")
        if of.parameter:
            return Ref(name, "type_parameter")
        return Ref(name, "external", external=of.name)

    def method_symbol(self, method: Method | MethodKey) -> str:
        """The symbol of a method; one that has none stands in that of what is around it."""
        key = method.key if isinstance(method, Method) else method
        return self.types.note_of(key).symbol

    def in_tests(self, path: str) -> bool:
        return self.assemblies.of(path).is_test

    # --- what can run ----------------------------------------------------------------------------

    @cached_property
    def _heirs(self) -> dict[str, list[Definition]]:
        """The classes that inherit from a type of the project, however far, by its key."""
        found: dict[str, list[Definition]] = defaultdict(list)
        for definition in self.types.definitions.values():
            for one in self.types.lineage(self.types.own_type(definition)):
                if one.key is not None and one.key != definition.key:
                    found[one.key].append(definition)
        return found

    def heirs(self, of: Type) -> list[Type]:
        """The classes that implement a type, with the type arguments that this asks of them."""
        found = []
        for definition in self._heirs.get(of.key or "", ()):
            if definition.note.kind == "interface" or "abstract" in definition.note.modifiers:
                continue
            own = self.types.own_type(definition)
            as_base = next(one for one in self.types.lineage(own) if one.key == of.key)
            env: dict[str, Type] = {}
            if _same(as_base, of, env):
                args = tuple(env.get(arg.name, arg) for arg in own.args)
                found.append(replace(own, args=args))
        return found

    def supplied(self, of: Type, path: str) -> list[Type]:
        """The classes the container builds for a type, for code at `path`."""
        in_tests = self.in_tests(path)
        found: dict[Type, None] = {}
        for supply in self.supplies:
            if supply.is_test and not in_tests or supply.provider is None:
                continue
            env: dict[str, Type] = {}
            if (supply.key.key, supply.key.name) != (of.key, of.name):
                continue
            if any(arg.name == "?" for arg in supply.key.args):  # typeof(IRepository<>)
                found.setdefault(replace(supply.provider, args=of.args))
            elif _same(supply.key, of, env):
                found.setdefault(supply.provider)
        return list(found)

    def running(self, method: Method, receiver: Type | None, path: str) -> Running:
        """What a call of a method can run besides the method itself."""
        note = self.types.note_of(method.key)
        if receiver is None or note.type is None or note.local or "static" in note.modifiers:
            return Running()
        definition = self.types.definitions[self.types.key_of(method.key.path, note.type)]
        promise = definition.note.kind == "interface" or "abstract" in note.modifiers
        if not promise or receiver.key is None:
            return Running()
        cached = (method, receiver, self.in_tests(path))
        if cached not in self._running:
            self._running[cached] = self._run(method, receiver, path)
        return self._running[cached]

    def _run(self, method: Method, receiver: Type, path: str) -> Running:
        for through, types in (
            ("di", self.supplied(receiver, path)),
            ("implementation", self.heirs(receiver)),
        ):
            if through == "implementation" and not self.in_tests(path):
                production = [t for t in types if not self._is_test_type(t)]
                types = production or types
            found: dict[Method, None] = {}
            for of in types:
                if (one := self.implementing(of, method)) is not None:
                    found.setdefault(one)
            if found:
                return Running(tuple(found), through)
        return Running()

    def _is_test_type(self, of: Type) -> bool:
        definition = self.types.definition(of)
        return definition is not None and self.in_tests(definition.parts[0][0])

    def implementing(self, of: Type, method: Method) -> Method | None:
        """The method of a class that stands for one of an interface or of a base."""
        note = self.types.note_of(method.key)
        own = [
            one
            for one in self.types.methods(of, note.name)
            if one.key != method.key
            and len(self.types.note_of(one.key).params) == len(note.params)
            and self.types.note_of(one.key).has_body
        ]
        wanted = [None if t is None else t.name for t in self.types.asks(method)]
        for one in own:
            if [None if t is None else t.name for t in self.types.asks(one)] == wanted:
                return one
        return own[0] if own else None

    # --- mediators -------------------------------------------------------------------------------

    @cached_property
    def _handlers(self) -> dict[str, list[Method]]:
        """The methods that handle a message, by the key of its type."""
        found: dict[str, list[Method]] = defaultdict(list)
        for definition in self.types.definitions.values():
            if "abstract" in definition.note.modifiers or definition.note.kind == "interface":
                continue
            own = self.types.own_type(definition)
            for one in self.types.lineage(own):
                if not one.name.endswith("Handler") or not one.args or one.args[0].key is None:
                    continue
                for name in _HANDLES:
                    for method in self.types.methods(own, name):
                        asked = self.types.asks(method)
                        if asked and asked[0] is not None and asked[0].key == one.args[0].key:
                            if method not in found[one.args[0].key]:
                                found[one.args[0].key].append(method)
        return found

    def mediated(self, called: Called, site: Site, at: At) -> list[Method] | None:
        """The handlers of what is sent through a mediator; None when none is in play."""
        receiver, expr = called.receiver, site.expr
        if isinstance(expr, New) or expr.name not in _MEDIATED or called.methods:
            return None
        if receiver is None or receiver.key is not None or receiver.name not in _MEDIATORS:
            return None
        message = self.evaluator.type_of(expr.arguments[0].value, at) if expr.arguments else None
        if message is None or message.key is None:
            return []
        found = self._handlers.get(message.key, [])
        if not self.in_tests(at.path):
            found = [method for method in found if not self.in_tests(method.key.path)]
        return found

    # --- sites -----------------------------------------------------------------------------------

    def sites(self) -> Iterator[tuple[str, Site, At]]:
        for path, notes in self.notes.items():
            for site in notes.sites:
                yield path, site, At(path, site.scope)

    def reference(self, path: str, site: Site, name: str) -> Ref:
        """Where a call or a `new` leads that is written as `name`."""
        at = At(path, site.scope)
        if isinstance(site.expr, New):
            made = self.types.resolve(site.expr.type, at) if site.expr.type else None
            return self.type_ref(made, name)
        called = self.evaluator.called(site.expr, at)
        handlers = self.mediated(called, site, at)
        if handlers is not None:
            ids = _ids(self.method_symbol(method) for method in handlers)
            if len(ids) == 1:
                return Ref(name, "symbol", ids[0])
            return Ref(name, "mediator", candidates=ids, through="mediator" if ids else None)
        if not called.methods:
            return Ref(name, called.why, external=called.external)
        first, others = called.methods[0], called.methods[1:]
        target = self.method_symbol(first)
        running = self.running(first, called.receiver, path)
        ids, through = _ids(map(self.method_symbol, running.methods)), running.through
        if not ids:
            ids, through = _ids(map(self.method_symbol, others)), "overload"
        ids = tuple(one for one in ids if one != target)
        return Ref(name, "symbol", target, candidates=ids, through=through if ids else None)


def _ids(symbols: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(symbols))


def _same(pattern: Type, of: Type, env: dict[str, Type]) -> bool:
    """Whether a type is what a pattern with type parameters asks for."""
    if pattern.parameter:
        return env.setdefault(pattern.name, of) == of
    if of.parameter or "?" in (of.name, pattern.name):
        return True
    if (pattern.key, pattern.name) != (of.key, of.name) or len(pattern.args) != len(of.args):
        return False
    return all(_same(a, b, env) for a, b in zip(pattern.args, of.args, strict=True))


def merged(refs: Sequence[Ref]) -> Ref:
    """One reference for calls that are written the same way in one function."""
    first = next((ref for ref in refs if ref.target is not None), refs[0])
    targets = _ids(ref.target for ref in refs if ref.target is not None)
    if len(targets) <= 1:
        return first
    others = dict.fromkeys((*first.candidates, *targets[1:]))
    others.update(dict.fromkeys(c for ref in refs for c in ref.candidates))
    others.pop(first.target or "", None)
    return replace(first, candidates=tuple(others), through="either")


def link_project(project: Project, extractors: Iterable[Extractor]) -> Links:
    linker = CSharpLinker(project)
    linker.facts = tuple(fact for reading in linker.readings for fact in reading.facts)
    linker.facts = [_resolved(linker, fact) for fact in linker.facts]
    # In the order of the extractors: the container comes first, the others ask what it holds.
    derived = [fact for extractor in extractors for fact in extractor.link(linker)]
    derived.sort(key=lambda fact: (fact.location.path, fact.location.start_line))
    numbered = number_facts(derived, {fact.id for fact in linker.facts})
    references = tuple(
        replace(reference, ref=_led(linker, reading.path, reference))
        for reading in linker.readings
        for reference in reading.references
    )
    return Links((), references, (*linker.facts, *numbered))


def _led(linker: CSharpLinker, path: str, reference: Reference) -> Ref:
    notes, name = linker.notes[path], reference.ref.name
    if reference.kind is ReferenceKind.BASE:
        for note in notes.types:
            if note.symbol == reference.owner and reference.position < len(note.bases):
                base = note.bases[reference.position]
                return linker.type_ref(linker.types.resolve(base, At(path, note.scope)), name)
        return Ref(name, "unknown")
    places = notes.calls.get((reference.owner, reference.text), ())
    if not places:
        return Ref(name, "builtin" if name == "nameof" else "other")
    return merged([linker.reference(path, notes.sites[place], name) for place in places])


def _resolved(linker: CSharpLinker, fact: Fact) -> Fact:
    """A fact of a reading with its names tied: they are types, written in the owner's scope."""
    refs = fact.refs()
    if not refs:
        return fact
    owner = linker.symbol(fact.owner) if fact.owner else None
    scope = owner.qualname if owner is not None else None
    path = fact.location.path
    return replace(fact, **{f: linker.resolve(path, scope, r.name) for f, r in refs.items()})
