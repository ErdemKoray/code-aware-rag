"""Data access through Entity Framework Core (S29).

A use is a place that names a set of a context (`db.Users`, `Set<User>()`, a field that holds one)
or that hands an entity to the context (`db.Add(user)`). What is done with it is read from the calls
that follow. The set of a generic repository is written once and used for many entities: there the
entity stays open, and every call of the repository from outside is a record of its own with the
entity it is closed with (`via="call"`).
"""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from functools import cached_property
from typing import Any

from coderag.adapters.contract import Extraction
from coderag.adapters.csharp.library import IDENTITY_CONTEXTS, IDENTITY_SETS, element
from coderag.adapters.csharp.link import CSharpLinker
from coderag.adapters.csharp.model import Call, Expr, Member, Name, Other, Site, This, Use
from coderag.adapters.csharp.services import location
from coderag.adapters.csharp.types import At, Definition, Method, MethodKey, Type
from coderag.adapters.records import (
    Concept,
    Confidence,
    DataAccess,
    Fact,
    Location,
    Operation,
)

CALL, SAVE, SQL = "call", "save", "sql"  # `via`; None is a use of a set or of an entity
TYPE_PARAMETER = "type_parameter"
UNTYPED = "untyped"  # the type of what is handed over cannot be told

_WRITES = frozenset(
    "Add AddAsync AddRange AddRangeAsync Update UpdateRange Attach AttachRange".split()
)
_DELETES = frozenset({"Remove", "RemoveRange"})
_BULK = {
    "ExecuteUpdate": Operation.WRITE,
    "ExecuteUpdateAsync": Operation.WRITE,
    "ExecuteDelete": Operation.DELETE,
    "ExecuteDeleteAsync": Operation.DELETE,
}
_HANDED = _WRITES | _DELETES | {"Entry", "Find", "FindAsync"}
_SAVES = frozenset({"SaveChanges", "SaveChangesAsync"})
_STATES = {
    "Added": Operation.WRITE,
    "Modified": Operation.WRITE,
    "Deleted": Operation.DELETE,
}
_STRENGTH = {Operation.READ: 0, Operation.WRITE: 1, Operation.DELETE: 2}
_CONTEXT = "DbContext"
_MAX_DEPTH = 8

Effect = tuple[Operation, Type]  # what is done, and to which entity


def operation_of(after: Sequence[str]) -> Operation:
    """What is done with a set, from the names that follow it."""
    first = after[0] if after else ""
    if first == "Local" and len(after) > 1:
        first = after[1]
    if first in _WRITES:
        return Operation.WRITE
    if first in _DELETES:
        return Operation.DELETE
    return next((_BULK[name] for name in after if name in _BULK), Operation.READ)


class DataExtractor:
    name = "efcore"
    version = 1
    capabilities = frozenset({Concept.DATA_ACCESS})

    def extract(self, file: Any) -> Extraction:
        return Extraction()

    def link(self, linker: CSharpLinker) -> Iterator[Fact]:
        yield from _Data(linker).facts()


class _Data:
    def __init__(self, linker: CSharpLinker) -> None:
        self._linker, self._types = linker, linker.types
        self._evaluator = linker.evaluator
        self._contexts: dict[Type, bool] = {}
        self._effects: dict[Method, tuple[Effect, ...]] = {}
        self._closed: dict[str, dict[str, None]] = defaultdict(dict)  # generic type -> entities

    def facts(self) -> Iterator[Fact]:
        yield from self._declared()
        calls = list(self._calls())  # first: they show what the generic classes are used with
        for path, use in self._uses:
            if (made := self._of_use(path, use)) is not None:
                yield made
        for path, site, at in self._linker.sites():
            if isinstance(site.expr, Call) and (made := self._of_site(path, site, at)) is not None:
                yield made
        yield from calls

    # --- contexts and sets -----------------------------------------------------------------------

    def is_context(self, of: Type | None) -> bool:
        """Whether a type is a context, or an interface that a context implements."""
        if of is None:
            return False
        if of not in self._contexts:
            lineage = list(self._types.lineage(of))
            found = any(
                one.key is None and (one.name == _CONTEXT or one.name in IDENTITY_CONTEXTS)
                for one in lineage
            )
            definition = self._types.definition(of)
            if not found and definition is not None and definition.note.kind == "interface":
                found = any(self.is_context(heir) for heir in self._linker.heirs(of))
            self._contexts[of] = found
        return self._contexts[of]

    @cached_property
    def _set_names(self) -> frozenset[str]:
        """The names that can stand for a set somewhere in the project."""
        names: set[str] = set()
        for notes in self._linker.notes.values():
            for note in notes.types:
                names |= {n for n, v in note.members.items() if v.type and _is_set(v.type.name)}
                if any(base.name.rpartition(".")[2] in IDENTITY_CONTEXTS for base in note.bases):
                    names |= IDENTITY_SETS
            for method in notes.methods:
                names |= {p.name for p in method.params if p.type and _is_set(p.type.name)}
        return frozenset(names)

    @cached_property
    def _uses(self) -> list[tuple[str, Use]]:
        return [
            (path, use)
            for path, notes in self._linker.notes.items()
            for use in notes.uses
            if use.expr.name in self._set_names
        ]

    def _declared(self) -> Iterator[Fact]:
        for definition in self._types.definitions.values():
            own = self._types.own_type(definition)
            if definition.note.kind != "class" or not self.is_context(own):
                continue
            for name, (value, at) in definition.members.items():
                if value.type is None or not _is_set(value.type.name) or not value.line:
                    continue
                of = self._types.resolve(value.type, at)
                entity = of.args[0] if of.args else None
                yield self._fact(
                    Location(at.path, value.line, value.line),
                    self._owner_of(definition, at, value.line),
                    Operation.DECLARE,
                    entity,
                    name,
                    own,
                )

    def _owner_of(self, definition: Definition, at: At, line: int) -> str:
        """The symbol of the declaration of a type that a line of a file is in."""
        for path, index in definition.parts:
            note = self._linker.notes[path].types[index]
            if path == at.path and note.scope == at.scope:
                return note.symbol
        return definition.symbol

    # --- uses ------------------------------------------------------------------------------------

    def _store_of(self, expr: Expr, at: At) -> Type | None:
        """The context a set belongs to, when it is named at the place."""
        if isinstance(expr, Member):
            of = self._evaluator.type_of(expr.of, at)
        else:
            around = next(self._types.around(at.path, at.scope), None)
            of = self._types.own_type(around, at.env) if around is not None else None
        return of if self.is_context(of) else None

    def _set_at(self, use: Use, at: At) -> Type | None:
        """The type of a use, when it names a set that is not in a local variable."""
        expr = use.expr
        if isinstance(expr, Name):
            held = self._evaluator.lookup(expr.name, at)
            if held is None or not hasattr(held, "local"):
                return None
            if held.local and not self._is_parameter(held.at, expr.name):
                return None
        of = self._evaluator.type_of(expr, at)
        return of if of is not None and of.key is None and _is_set(of.name) else None

    def _is_parameter(self, at: At, name: str) -> bool:
        index = self._types.notes[at.path].scopes[at.scope].method
        if index is None:
            return False
        note = self._types.notes[at.path].methods[index]
        return any(param.name == name for param in note.params)

    def _of_use(self, path: str, use: Use) -> Fact | None:
        at = At(path, use.scope)
        if use.kept and not use.after:
            return None  # only stored; what is done with it is done elsewhere
        of = self._set_at(use, at)
        if of is None or use.target:
            return None
        entity = of.args[0] if of.args else None
        store = self._store_of(use.expr, at)
        return self._fact(
            Location(path, use.line, use.line),
            use.owner,
            operation_of(use.after),
            entity,
            use.expr.name if store is not None else None,
            store,
            at=at,
        )

    def _of_site(self, path: str, site: Site, at: At) -> Fact | None:
        call = site.expr
        assert isinstance(call, Call)
        name = call.name
        if name == "Set":
            if site.kept and not site.after or len(call.types) != 1:
                return None
            of = self._evaluator.type_of(call, at)
            if of is None or of.key is not None or of.name != "DbSet":
                return None
            store = self._receiver(call, at)
            return self._fact(
                Location(path, site.first_line, site.first_line),
                site.owner,
                operation_of(site.after),
                of.args[0],
                None,
                store,
                at=at,
            )
        if name in _SAVES:
            store = self._receiver(call, at)
            if not self.is_context(store):
                return None
            return self._fact(
                location(path, site), site.owner, Operation.WRITE, None, None, store, via=SAVE
            )
        if name.startswith(("ExecuteSql", "SqlQuery")):
            receiver = self._evaluator.type_of_receiver(call, at)
            if receiver is None or receiver.name != "DatabaseFacade":
                return None
            operation = Operation.WRITE if name.startswith("Execute") else Operation.READ
            return self._fact(
                location(path, site), site.owner, operation, None, None, None, via=SQL
            )
        if name in _HANDED:
            return self._handed(path, site, call, at)
        return None

    def _receiver(self, call: Call, at: At) -> Type | None:
        if isinstance(call.function, Member):
            return self._evaluator.type_of_receiver(call, at)
        around = next(self._types.around(at.path, at.scope), None)
        return self._types.own_type(around, at.env) if around is not None else None

    def _handed(self, path: str, site: Site, call: Call, at: At) -> Fact | None:
        """`db.Add(user)`: the entity is what is handed over."""
        store = self._receiver(call, at)
        if store is None or not self.is_context(store):
            return None
        if self._evaluator.called(call, at).methods:
            return None  # a method the project has given the context
        name = call.name
        entity: Type | None = None
        if call.types:
            entity = self._types.resolve(call.types[0], at)
        elif call.arguments and not name.startswith("Find"):
            entity = self._evaluator.type_of(call.arguments[0].value, at)
            if entity is not None and (held := element(entity)) is not None:
                entity = held
        if name == "Entry":
            operation = Operation.READ
            if site.after[:1] == ("State",) and isinstance(site.assigned, Member):
                operation = _STATES.get(site.assigned.name, Operation.READ)
            elif "SetValues" in site.after or (
                site.after[-1:] == ("IsModified",) and site.assigned == Other("true")
            ):
                # Entry(x).CurrentValues.SetValues(y), Entry(x).Property(p).IsModified = true
                operation = Operation.WRITE
        else:
            operation = operation_of((name,))
        return self._fact(
            Location(path, site.first_line, site.first_line),
            site.owner,
            operation,
            entity,
            None,
            store,
            at=at,
        )

    # --- generic repositories --------------------------------------------------------------------

    def _calls(self) -> Iterator[Fact]:
        for path, site, at in self._linker.sites():
            call = site.expr
            if not isinstance(call, Call):
                continue
            called = self._evaluator.called(call, at)
            if not called.methods or called.extends:
                continue
            method = called.methods[0]
            if not self._of_generic(method):
                continue
            effects = self._reached(method, called.receiver, path)
            found: dict[Type, Operation] = {}
            for operation, entity in effects:
                strongest = found.get(entity, Operation.READ)
                found[entity] = max(strongest, operation, key=_STRENGTH.__getitem__)
            for entity, operation in found.items():
                if entity.is_open or entity.name == "?":
                    continue  # inside of the generic class itself
                yield self._fact(
                    Location(path, site.first_line, site.first_line),
                    site.owner,
                    operation,
                    entity,
                    None,
                    called.receiver,
                    via=CALL,
                    more=(self._linker.method_symbol(method),),
                )

    def _of_generic(self, method: Method) -> bool:
        note = self._types.note_of(method.key)
        return note.type is not None and bool(
            self._types.definitions[self._types.key_of(method.key.path, note.type)].note.generics
        )

    def _reached(self, method: Method, receiver: Type | None, path: str) -> list[Effect]:
        """What a call does to the entities that a type argument names."""
        running = self._linker.running(method, receiver, path).methods
        found: dict[Effect, None] = {}
        for one in running or (method,):
            for operation, entity in self._effects_of(one.key):
                if not entity.parameter:
                    continue  # it is the same whatever the class is used for
                closed = dict(one.env).get(entity.name)
                if closed is not None:
                    found.setdefault((operation, closed))
                    if closed.key is not None and not closed.is_open:
                        self._used_with(one.key, closed)
        return list(found)

    def _used_with(self, method: MethodKey, entity: Type) -> None:
        note = self._types.note_of(method)
        definition = self._types.definition(entity)
        if note.type is not None and definition is not None:
            self._closed[self._types.key_of(method.path, note.type)].setdefault(definition.symbol)

    @cached_property
    def _bodies(self) -> dict[MethodKey, tuple[list[Use], list[Site]]]:
        """The uses and calls of each method of a generic class, those in lambdas included."""
        found: dict[MethodKey, tuple[list[Use], list[Site]]] = defaultdict(lambda: ([], []))
        for path, notes in self._linker.notes.items():
            generic = {
                index
                for index, note in enumerate(notes.methods)
                if note.type is not None
                and self._types.definitions[self._types.key_of(path, note.type)].note.generics
            }
            if not generic:
                continue
            for position, places in enumerate((notes.uses, notes.sites)):
                for place in places:
                    index = self._outermost(path, place.scope)
                    if index in generic:
                        found[MethodKey(path, index)][position].append(place)  # type: ignore
        return found

    def _outermost(self, path: str, scope: int) -> int | None:
        """The method of a type that a scope is in, whatever local functions are in between."""
        notes = self._linker.notes[path]
        index = self._types.method_around(path, scope)
        while index is not None and notes.methods[index].local:
            parent = notes.scopes[notes.methods[index].scope].parent
            outer = self._types.method_around(path, parent)
            if outer is None:
                break
            index = outer
        return index

    def _effects_of(self, key: MethodKey, depth: int = 0) -> tuple[Effect, ...]:
        """What a method of a generic class does to sets of its type parameters, also through the
        other methods of the class."""
        method = Method(key)
        if method in self._effects:
            return self._effects[method]
        if depth > _MAX_DEPTH:
            return ()
        self._effects[method] = ()  # methods that call each other end here
        found: dict[Effect, None] = {}
        uses, sites = self._bodies.get(key, ((), ()))
        for use in uses:
            if use.expr.name not in self._set_names or use.kept and not use.after:
                continue
            of = self._set_at(use, At(key.path, use.scope))
            if of is not None and of.args and of.args[0].parameter:
                found.setdefault((operation_of(use.after), of.args[0]))
        for site in sites:
            if not isinstance(site.expr, Call):
                continue
            at = At(key.path, site.scope)
            made = self._of_site(key.path, site, at)
            if isinstance(made, DataAccess) and made.open == TYPE_PARAMETER and made.entity is None:
                for name in self._parameters(key):
                    if self._names_entity(site, at, name):
                        found.setdefault((made.operation, Type(name, parameter=True)))
            called = self._evaluator.called(site.expr, at)
            if not called.methods or not self._of_generic(called.methods[0]):
                continue
            of_function = site.expr.function
            inside = isinstance(of_function, Name) or (
                isinstance(of_function, Member) and isinstance(of_function.of, This)
            )
            inner = called.methods[0]
            targets = (
                (inner,)
                if inside
                else self._linker.running(inner, called.receiver, key.path).methods or (inner,)
            )
            for target in targets:
                for operation, entity in self._effects_of(target.key, depth + 1):
                    closed = dict(target.env).get(entity.name)
                    if closed is not None and closed.parameter:
                        found.setdefault((operation, closed))
        self._effects[method] = tuple(found)
        return self._effects[method]

    def _parameters(self, key: MethodKey) -> tuple[str, ...]:
        note = self._types.note_of(key)
        if note.type is None:
            return ()
        return self._types.definitions[self._types.key_of(key.path, note.type)].note.generics

    def _names_entity(self, site: Site, at: At, name: str) -> bool:
        """Whether the entity a call uses is a type parameter."""
        call = site.expr
        assert isinstance(call, Call)
        if call.types:
            return self._types.resolve(call.types[0], at) == Type(name, parameter=True)
        of = self._evaluator.type_of(call.arguments[0].value, at) if call.arguments else None
        held = element(of) or of
        return held == Type(name, parameter=True)

    # --- the record ------------------------------------------------------------------------------

    def _fact(
        self,
        place: Location,
        owner: str,
        operation: Operation,
        entity: Type | None,
        collection: str | None,
        store: Type | None,
        *,
        via: str | None = None,
        at: At | None = None,
        more: Iterable[str] = (),
    ) -> DataAccess:
        why, candidates, ref = None, (), None
        if entity is not None and (entity.parameter or entity.name == "?"):
            why, entity = TYPE_PARAMETER if entity.parameter else UNTYPED, None
            if at is not None:
                around = next(self._types.around(at.path, at.scope), None)
                candidates = tuple(self._closed.get(around.key, ())) if around is not None else ()
        elif entity is None and via is None:
            why = UNTYPED
        if entity is not None:
            ref = self._linker.type_ref(entity, str(entity))
        of_store = self._linker.type_ref(store, str(store)) if store is not None else None
        targets = [one.target for one in (ref, of_store) if one is not None and one.target]
        return DataAccess(
            location=place,
            framework=DataExtractor.name,
            confidence=Confidence.HIGH if why is None else Confidence.LOW,
            owner=owner,
            derived_from=tuple(dict.fromkeys((*targets, *more))) or (owner,),
            operation=operation,
            entity=ref,
            collection=collection,
            store=of_store,
            via=via,
            open=why,
            candidates=candidates,
        )


def _is_set(name: str) -> bool:
    return name.rpartition(".")[2] == "DbSet"
