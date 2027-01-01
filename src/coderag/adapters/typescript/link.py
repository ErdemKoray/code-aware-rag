"""Tie the names of a TypeScript or JavaScript project to what they mean (S28).

A name leads where the code says: through imports, re-exports, aliases of the configuration,
objects (`api.getUsers`), what a hook returns (`const { save } = useUsers()`), classes and the types
of their fields (`constructor(private repo: Repository)`). Nothing is tied by its name alone: what
does not lead to a definition says why.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace
from functools import cached_property

from coderag.adapters.contract import Extractor, FileReading, Links, Project
from coderag.adapters.records import (
    MODULE,
    RESOLUTIONS,
    ApiCall,
    Fact,
    Ref,
    ReferenceKind,
    Symbol,
    number_facts,
)
from coderag.adapters.typescript.evaluate import (
    GLOBALS,
    Client,
    Cls,
    Context,
    Evaluator,
    External,
    Fn,
    Global,
    Instance,
    Module,
    Obj,
    OfType,
    Shared,
    Value,
    Var,
    Verb,
)
from coderag.adapters.typescript.expressions import (
    Call,
    Expr,
    From,
    Member,
    Name,
    Object,
    Scope,
    ScriptNotes,
    dotted,
)
from coderag.adapters.typescript.modules import Modules
from coderag.scan import is_test_path

NAME = "typescript"  # of the adapter, and of its notes in a reading
# Words of the name of a class, or folders, that say that something stands in for the real one.
_STAND_INS = frozenset("mock mocks mocked fake fakes stub stubs dummy spy".split())
_STAND_IN_FOLDERS = _STAND_INS | {"__mocks__", "fixtures", "__fixtures__", "testing"}
_MAX_CONTEXTS = 4  # of which one is provided with what comes out of the next
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


class ScriptLinker:
    """The `Linker` the extractors get."""

    def __init__(self, project: Project) -> None:
        self.readings: Sequence[FileReading] = sorted(project.readings, key=lambda r: r.path)
        notes: dict[str, ScriptNotes] = {r.path: r.notes[NAME] for r in self.readings}
        self.modules = Modules(notes, project.configs)
        self.evaluator = Evaluator(notes, self.modules)
        self.facts: Sequence[Fact] = ()
        self.derived_calls: list[ApiCall] | None = None  # shared by the extractors of calls
        self._symbols: dict[str, Symbol] = {}
        self._named: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
        for reading in self.readings:
            for symbol in reading.symbols:
                self._symbols[symbol.id] = symbol
                self._named[symbol.path, symbol.qualname].append(symbol)

    def facts_in(self, path: str) -> list[Fact]:
        return [fact for fact in self.facts if fact.location.path == path]

    def named(self, path: str, qualname: str) -> Sequence[Symbol]:
        return self._named.get((path, qualname), ())

    def symbol(self, symbol_id: str) -> Symbol:
        return self._symbols[symbol_id]

    def resolve(self, path: str, scope: str | None, name: str) -> Ref:
        found = self.named(path, scope or MODULE)
        scopes = self.evaluator.notes[path].scopes
        ids = {symbol.id for symbol in found}
        index = next((i for i, one in enumerate(scopes) if one.symbol in ids), 0)
        return self.dotted(path, index, name)

    def dotted(self, path: str, scope: int, name: str) -> Ref:
        """A name as it is written in a scope of a file, or a module: `./pages/Home`."""
        if "/" in name:
            leads = self.modules.of(path, name)
            symbol = self.default_of(leads.path) if leads.path is not None else None
            return _to(name, symbol) if symbol else Ref(name, "import")
        return self.ref(path, scope, name, dotted(name))

    def ref(self, path: str, scope: int, name: str, expr: Expr) -> Ref:
        """Where an expression leads that is written as `name`."""
        context = Context(path, scope)
        value = self.evaluator.each_way(lambda: self.evaluator.value(expr, context))[0]
        symbol = self._symbol_of(value) or self._defined(path, scope, expr)
        if symbol is not None:
            return _to(name, symbol)
        if isinstance(value, Var) and value.of_type is not None:
            promised = self._promised(name, value.of_type, path)
            if promised is not None:
                return promised
        if isinstance(value, Var) and value.shared is not None:
            provided = self._read(value.shared, path)
            ids = tuple(symbol.id for symbol in provided if symbol is not None)
            if len(ids) == len(provided) == 1:
                return Ref(name, "symbol", ids[0])
            if ids:
                return Ref(name, value.why, candidates=ids, through="provider")
        match value:
            case External():
                return Ref(name, "external", external=value.full)
            case Verb(client, method):
                return Ref(name, "external", external=f"{client.package}.{method}")
            case Client(_, package):
                return Ref(name, "external", external=package)
            case Global(whole):
                known = not GLOBALS.isdisjoint((whole.partition(".")[0], name.partition(".")[0]))
                return Ref(name, "builtin" if known else "unknown")
            case Fn():
                return Ref(name, "local")
            case Var(_, why) if why in RESOLUTIONS:
                return Ref(name, why)
        return Ref(name, "variable")

    def _promised(self, name: str, asked: OfType, path: str) -> Ref | None:
        """A method that an interface or an abstract class promises: that of the class behind it,
        or, when there are several, all of them as candidates."""
        if asked.member is None:
            return None
        written = dotted(asked.type)
        of = self.evaluator.value(written, Context(asked.path))
        if isinstance(of, External):
            return Ref(name, "external", external=f"{of.full}.{asked.member}")
        promise = self._symbol_of(of) or self._defined(asked.path, 0, written)
        found = self._implementing(promise.id, asked.member, path) if promise is not None else []
        if promise is None or not found:
            return None
        if len(found) == 1:
            return _to(name, found[0])
        ids = tuple(symbol.id for symbol in found)
        return Ref(name, "symbol", promise.id, candidates=ids, through="implementation")

    def _implementing(self, of: str, member: str, path: str) -> list[Symbol]:
        """The methods of the classes that are a type, for code in a file. What stands in for the
        real class in tests is none for other code."""
        found: dict[str, Symbol] = {}
        seen, waiting = {of}, [of]
        for one in waiting:
            for below in self._below.get(one, ()):
                if below in seen:
                    continue
                seen.add(below)
                waiting.append(below)
                cls = self._classes.get(below)
                if cls is None or (_stands_in(below) and not is_test_path(path)):
                    continue
                method = self.evaluator.member(Instance(cls), member)
                symbol = self._symbol_of(method)
                if symbol is not None:
                    found.setdefault(symbol.id, symbol)
        return list(found.values())

    @cached_property
    def _below(self) -> dict[str, list[str]]:
        """The types that extend or implement a type, by its id."""
        below: dict[str, list[str]] = defaultdict(list)
        for reading in self.readings:
            names = reading.notes[NAME].names
            for reference, (scope, expr) in zip(reading.references, names, strict=True):
                if reference.kind is ReferenceKind.BASE:
                    base = self.ref(reading.path, scope, reference.ref.name, expr).target
                    if base is not None:
                        below[base].append(reference.owner)
        return below

    @cached_property
    def _classes(self) -> dict[str, Cls]:
        return {
            note.symbol: Cls(path, index)
            for path, notes in self.evaluator.notes.items()
            for index, note in enumerate(notes.classes)
            if note.symbol is not None
        }

    # --- contexts of React -----------------------------------------------------------------------

    def _read(self, shared: Shared, path: str, depth: int = 0) -> list[Symbol | None]:
        """The definitions that code in a file can get out of a context: those its Providers give,
        or, when nothing provides it, the one it is made with. None is for a Provider that gives
        something else. What stands in for a Provider in tests is none for other code."""
        if shared.read is None or depth > _MAX_CONTEXTS:
            return [None]
        found: dict[str | None, Symbol | None] = {}
        for context, expr in self._given(shared, path):
            value = self.evaluator.each_way(lambda c=context, e=expr: self._part(shared, e, c))[0]
            if isinstance(value, Var) and value.shared is not None:  # out of another context
                symbols = self._read(value.shared, path, depth + 1)
            else:
                symbols = [self._symbol_of(value) or self._around(value)]
            for symbol in symbols:
                found.setdefault(symbol.id if symbol is not None else None, symbol)
        return list(found.values())

    def _part(self, shared: Shared, expr: Expr, context: Context) -> Value:
        value = self.evaluator.value(expr, context)
        for name in shared.read or ():
            value = self.evaluator.part(value, name)
        return value

    def _given(self, shared: Shared, path: str) -> list[tuple[Context, Expr]]:
        place = (shared.path, shared.name)
        real = [
            (context, expr)
            for context, expr, owner in self._providers.get(place, ())
            if is_test_path(path) or not _stands_in(owner)
        ]
        if real:
            return real
        notes = self.evaluator.notes[shared.path]
        made = notes.scopes[0].values.get(shared.name) or notes.exports.get(shared.name)
        default = made.arguments[:1] if isinstance(made, Call) else ()
        return [(Context(shared.path), expr) for expr in default]

    @cached_property
    def _providers(self) -> dict[tuple[str, str], list[tuple[Context, Expr, str]]]:
        """What the Providers of a context give, by the file and the name of the context:
        `<X.Provider value={...}>`, and since React 19 `<X value={...}>`."""
        found: dict[tuple[str, str], list[tuple[Context, Expr, str]]] = defaultdict(list)
        evaluator = self.evaluator
        for path, notes in evaluator.notes.items():
            for site in notes.sites:
                given = site.call.arguments[0] if site.is_tag else None
                keys = {key for key, _ in given.entries} if isinstance(given, Object) else set()
                if given is None or keys.isdisjoint(("value", None)):
                    continue
                context = Context(path, site.scope)
                tag = evaluator.each_way(
                    lambda c=context, f=site.call.function: evaluator.value(f, c)
                )[0]
                shared = tag.shared if isinstance(tag, Var) else None
                if shared is not None and shared.path and shared.read is None:
                    row = (context, Member(given, "value"), site.owner)
                    found[shared.path, shared.name].append(row)
        return found

    def _around(self, value: Value) -> Symbol | None:
        """The definition a function is written in that is none of its own: the component of
        `const login = async () => {...}`."""
        if not isinstance(value, Fn):
            return None
        scopes = self.evaluator.notes[value.path].scopes
        scope: int | None = value.scope
        while scope and scopes[scope].symbol is None:  # not up to the file itself
            scope = scopes[scope].parent
        found = scopes[scope].symbol if scope else None
        return self._symbols.get(found) if found is not None else None

    # --- definitions -----------------------------------------------------------------------------

    def _symbol_of(self, value: Value) -> Symbol | None:
        """The definition behind a value."""
        found: str | None = None
        match value:
            case Fn(path, scope):
                note = self.evaluator.notes[path].scopes[scope]
                found = note.symbol
                if found is None and value.this is not None and note.within is not None:
                    found = self.evaluator.notes[path].classes[note.within].symbol
            case Cls():
                found = self.evaluator.class_note(value).symbol
            case Module(path):  # what `lazy(() => import("./Page"))` shows
                return self.default_of(path)
            case Obj() if any(key == "default" for key, _ in value.entries):
                return self._symbol_of(self.evaluator.member(value, "default"))
        return self._symbols.get(found) if found is not None else None

    def default_of(self, path: str) -> Symbol | None:
        """The definition a file exports by default."""
        exported = self.evaluator.exported(path, "default")
        found = self._symbol_of(exported) if exported is not None else None
        if found is not None:
            return found
        if path not in self.evaluator.notes:
            return None
        written = self.evaluator.notes[path].exports.get("default")
        if written is not None and (found := self._defined(path, 0, written)) is not None:
            return found
        return next(iter(self.named(path, "default")), None)

    def _defined(self, path: str, scope: int, expr: Expr) -> Symbol | None:
        """A definition found by following its name from file to file: for what is defined and has
        no value here, such as `const useStore = create(...)`."""
        names: list[str] = []
        while isinstance(expr, Member):
            names.insert(0, expr.name)
            expr = expr.of
        if not isinstance(expr, Name) or self.evaluator.holds(expr.name, Context(path, scope)):
            return None  # of the function around it; a type has no value, so it is in no scope
        name = expr.name
        for _ in range(20):
            values = self.evaluator.notes[path].scopes[0].values
            written = values.get(name)
            if not isinstance(written, From):
                break
            target = self.modules.of(path, written.module).path
            if target is None:
                return None
            wanted = written.name
            if wanted is None:
                if not names:
                    return None
                wanted = names.pop(0)
            found = self._exporter(target, wanted)
            if found is None:
                return None
            path, name = found
        for symbol in self.named(path, ".".join((name, *names))):
            return symbol
        return None

    def _exporter(self, path: str, name: str, depth: int = 0) -> tuple[str, str] | None:
        """(file, local name) of what a file exports under a name."""
        notes = self.evaluator.notes.get(path)
        if notes is None or depth > 20:
            return None
        written = notes.exports.get(name)
        if isinstance(written, Name):
            return path, written.name
        if isinstance(written, From) and written.name is not None:
            target = self.modules.of(path, written.module).path
            return self._exporter(target, written.name, depth + 1) if target else None
        if written is not None:
            return path, name
        for module in notes.stars:
            target = self.modules.of(path, module).path
            if target and (found := self._exporter(target, name, depth + 1)) is not None:
                return found
        return None

    def scope_of(self, owner: str | None, path: str) -> int:
        scopes: Sequence[Scope] = self.evaluator.notes[path].scopes
        return next((i for i, one in enumerate(scopes) if owner and one.symbol == owner), 0)


def _to(name: str, symbol: Symbol) -> Ref:
    return Ref(name, "symbol", symbol.id)


def _stands_in(symbol_id: str) -> bool:
    """Whether a class is made for tests: by its file, a folder or its name (`MockUsers`)."""
    path, _, qualname = symbol_id.partition("::")
    words = {word.lower() for word in _WORD.findall(qualname)}
    folders = set(path.split("/")[:-1])
    return is_test_path(path) or bool(words & _STAND_INS or folders & _STAND_IN_FOLDERS)


def link_project(project: Project, extractors: Iterable[Extractor]) -> Links:
    linker = ScriptLinker(project)
    imports = [
        replace(row, target_path=linker.modules.of(row.path, row.written).path)
        for reading in linker.readings
        for row in reading.imports
    ]
    references = [
        replace(reference, ref=linker.ref(reading.path, scope, reference.ref.name, expr))
        for reading in linker.readings
        for reference, (scope, expr) in zip(
            reading.references, reading.notes[NAME].names, strict=True
        )
    ]
    facts = [
        _resolved(linker, reading, fact) for reading in linker.readings for fact in reading.facts
    ]
    linker.facts = facts
    derived = [fact for extractor in extractors for fact in extractor.link(linker)]
    derived.sort(key=lambda fact: (fact.location.path, fact.location.start_line))
    numbered = number_facts(derived, {fact.id for fact in facts})
    return Links(tuple(imports), tuple(references), (*facts, *numbered))


def _resolved(linker: ScriptLinker, reading: FileReading, fact: Fact) -> Fact:
    refs = fact.refs()
    if not refs:
        return fact
    path, line = reading.path, fact.location.start_line
    sites = (s for s in reading.notes[NAME].sites if s.first_line == line and not s.is_tag)
    scope = next((site.scope for site in sites), linker.scope_of(fact.owner, path))
    return replace(fact, **{field: linker.dotted(path, scope, r.name) for field, r in refs.items()})
