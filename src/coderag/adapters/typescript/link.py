"""Tie the names of a TypeScript or JavaScript project to what they mean (S28).

A name leads where the code says: through imports, re-exports, aliases of the configuration,
objects (`api.getUsers`), what a hook returns (`const { save } = useUsers()`) and classes. Nothing
is tied by its name alone: what does not lead to a definition says why.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace

from coderag.adapters.contract import Extractor, FileReading, Links, Project
from coderag.adapters.records import (
    MODULE,
    RESOLUTIONS,
    ApiCall,
    Fact,
    Ref,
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
    Module,
    Obj,
    Value,
    Var,
    Verb,
)
from coderag.adapters.typescript.expressions import Expr, From, Member, Name, Scope, ScriptNotes
from coderag.adapters.typescript.modules import Modules

NAME = "typescript"  # of the adapter, and of its notes in a reading


def dotted(text: str) -> Expr:
    first, *others = text.split(".")
    made: Expr = Name(first)
    for name in others:
        made = Member(made, name)
    return made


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
        match value:
            case External():
                return Ref(name, "external", external=value.full)
            case Verb(_, method):
                return Ref(name, "external", external=f"axios.{method}")
            case Client():
                return Ref(name, "external", external="axios")
            case Global(whole):
                known = not GLOBALS.isdisjoint((whole.partition(".")[0], name.partition(".")[0]))
                return Ref(name, "builtin" if known else "unknown")
            case Fn():
                return Ref(name, "local")
            case Var(_, why) if why in RESOLUTIONS:
                return Ref(name, why)
        return Ref(name, "variable")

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
    sites = (s for s in reading.notes[NAME].sites if s.first_line == line)
    scope = next((site.scope for site in sites), linker.scope_of(fact.owner, path))
    return replace(fact, **{field: linker.dotted(path, scope, r.name) for field, r in refs.items()})
