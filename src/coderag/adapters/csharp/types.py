"""The types of a C# project unit: where a name of a type leads, what a type has and inherits (S29).

Names lead where the language says: type parameters, nested types, the namespaces around the code,
then what is imported. A name that leads nowhere is a type of a library and is known by its name
alone. Nothing is found by being the only one of its name.
"""

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from coderag.adapters.csharp.model import (
    ARRAY,
    TUPLE,
    CSharpNotes,
    MethodNote,
    TypeNote,
    TypeRef,
    Value,
)
from coderag.adapters.csharp.projects import Assemblies

_MAX_BASES = 30


@dataclass(frozen=True, slots=True)
class Type:
    """A type with its arguments filled in."""

    name: str  # without its namespace
    args: tuple["Type", ...] = ()
    key: str | None = None  # of its definition; None: it belongs to a library
    parameter: bool = False  # a type parameter whose argument is not known here

    def __str__(self) -> str:
        if self.name == ARRAY:
            return f"{self.args[0]}[]"
        return f"{self.name}<{', '.join(map(str, self.args))}>" if self.args else self.name

    @property
    def is_open(self) -> bool:
        return self.parameter or any(arg.is_open for arg in self.args)


UNKNOWN = Type("?")
Env = tuple[tuple[str, Type], ...]  # what the type parameters stand for


@dataclass(frozen=True, slots=True)
class At:
    """A place in the code, and what the type parameters stand for there."""

    path: str
    scope: int
    env: Env = ()


@dataclass(frozen=True, slots=True)
class MethodKey:
    path: str
    index: int


@dataclass(frozen=True, slots=True)
class Method:
    """A method of a type whose arguments are known."""

    key: MethodKey
    env: Env = ()


@dataclass(slots=True)
class Definition:
    """A type with all its partial declarations."""

    key: str
    full: str  # with its namespace, and the types around it
    assembly: str | None
    note: TypeNote  # the first declaration
    parts: list[tuple[str, int]] = field(default_factory=list)
    members: dict[str, tuple[Value, At]] = field(default_factory=dict)
    methods: dict[str, list[MethodKey]] = field(default_factory=lambda: defaultdict(list))
    outer: str | None = None

    @property
    def symbol(self) -> str:
        return self.note.symbol


class Types:
    def __init__(self, notes: Mapping[str, CSharpNotes], assemblies: Assemblies) -> None:
        self.notes = notes
        self.assemblies = assemblies
        self.definitions: dict[str, Definition] = {}
        self._full: dict[str, list[str]] = defaultdict(list)  # "N.C`1" -> keys
        self._namespaces: set[str] = set()
        self._of_part: dict[tuple[str, int], str] = {}
        self._bases: dict[Type, tuple[Type, ...]] = {}
        self._everywhere: dict[str | None, list] = defaultdict(list)
        self._found: dict[tuple[str, str | None, str, int], str | None] = {}
        for path, said in notes.items():
            for name in said.namespaces:
                parts = name.split(".")
                self._namespaces.update(".".join(parts[:n]) for n in range(1, len(parts) + 1))
            everywhere = [using for using in said.usings if using.everywhere]
            self._everywhere[assemblies.of(path).path] += everywhere
            for index in range(len(said.types)):
                self._define(path, index)
        for path, said in notes.items():
            for index, method in enumerate(said.methods):
                if method.type is not None and not method.local:
                    owner = self.definitions[self._of_part[path, method.type]]
                    owner.methods[method.name].append(MethodKey(path, index))

    def _define(self, path: str, index: int) -> None:
        note = self.notes[path].types[index]
        assembly = self.assemblies.of(path).path
        outer = self._of_part[path, note.outer] if note.outer is not None else None
        before = self.definitions[outer].full if outer is not None else note.namespace
        name = f"{note.name}`{len(note.generics)}" if note.generics else note.name
        full = f"{before}.{name}" if before else name
        key = f"{assembly or ''}|{full}"
        made = self.definitions.get(key)
        if made is None or not ("partial" in note.modifiers or note.kind == "interface"):
            if made is not None:  # two types of one name, one of which is not compiled
                key = f"{key}#{path}#{index}"
            made = self.definitions[key] = Definition(key, full, assembly, note, outer=outer)
            self._full[full].append(key)
        if not made.note.own and note.own:
            made.note = note
        made.parts.append((path, index))
        self._of_part[path, index] = key
        for member, value in note.members.items():
            made.members.setdefault(member, (value, At(path, note.scope)))

    # --- places ----------------------------------------------------------------------------------

    def note_of(self, method: MethodKey) -> MethodNote:
        return self.notes[method.path].methods[method.index]

    def key_of(self, path: str, index: int) -> str:
        """The key of the type that is declared at a place of a file."""
        return self._of_part[path, index]

    def definition(self, of: Type | None) -> Definition | None:
        return self.definitions.get(of.key) if of is not None and of.key is not None else None

    def around(self, path: str, scope: int | None) -> Iterator[Definition]:
        """The types a scope is in, the innermost first."""
        scopes = self.notes[path].scopes
        while scope is not None:
            if (index := scopes[scope].type) is not None:
                yield self.definitions[self._of_part[path, index]]
            scope = scopes[scope].parent

    def method_around(self, path: str, scope: int | None) -> int | None:
        scopes = self.notes[path].scopes
        while scope is not None and scopes[scope].type is None:
            if scopes[scope].method is not None:
                return scopes[scope].method
            scope = scopes[scope].parent
        return None

    def own_type(self, definition: Definition, env: Env = ()) -> Type:
        """A type as the code inside it sees itself."""
        known = dict(env)
        args = (known.get(name, Type(name, parameter=True)) for name in definition.note.generics)
        return Type(definition.note.name, tuple(args), definition.key)

    def env_of(self, of: Type) -> Env:
        definition = self.definition(of)
        if definition is None:
            return ()
        return tuple(zip(definition.note.generics, of.args, strict=False))

    def sees(self, path: str, definition: Definition) -> bool:
        seen = self.assemblies.seen_from(self.assemblies.of(path))
        return definition.assembly in seen

    # --- names of types --------------------------------------------------------------------------

    def resolve(self, ref: TypeRef, at: At) -> Type:
        """What a type written at a place is."""
        args = tuple(self.resolve(arg, at) if arg.name else UNKNOWN for arg in ref.args)
        if ref.name in (ARRAY, TUPLE):
            return Type(ref.name, args)
        if not args and "." not in ref.name:
            if (held := dict(at.env).get(ref.name)) is not None:
                return held
            if self.is_parameter(ref.name, at):
                return Type(ref.name, parameter=True)
            for using in self._usings(at.path):
                if using.alias == ref.name and using.type is not None:
                    return self.resolve(using.type, At(at.path, 0))
        key = self.find(ref.name, len(ref.args), at)
        simple = ref.name.rpartition(".")[2]
        return Type(simple, args, key)

    def is_parameter(self, name: str, at: At) -> bool:
        return self.constraints(name, at) is not None

    def constraints(self, name: str, at: At) -> tuple[TypeRef, ...] | None:
        """What a type parameter must be; None when no such parameter is in sight."""
        notes = self.notes[at.path]
        scope: int | None = at.scope
        while scope is not None:
            one = notes.scopes[scope]
            held = (
                notes.methods[one.method]
                if one.method is not None
                else notes.types[one.type]
                if one.type is not None
                else None
            )
            if held is not None and name in held.generics:
                return held.constraints.get(name, ())
            scope = one.parent
        return None

    def _usings(self, path: str) -> list:
        return [*self.notes[path].usings, *self._everywhere[self.assemblies.of(path).path]]

    def imported(self, path: str) -> set[str]:
        """The namespaces a file imports, those of its project included."""
        found = {u.name for u in self._usings(path) if u.alias is None and not u.static}
        return found | set(self.assemblies.of(path).usings)

    def statics(self, path: str) -> list[Type]:
        """The types whose members a file names without them."""
        names = [u.name for u in self._usings(path) if u.static]
        names += self.assemblies.of(path).statics
        found = (self.resolve(TypeRef(name), At(path, 0)) for name in names)
        return [one for one in found if one.key is not None]

    def find(self, name: str, arity: int, at: At) -> str | None:
        """The key of a type named at a place."""
        around = next((d for d in self.around(at.path, at.scope)), None)
        cached = (at.path, around.key if around else None, name, arity)
        if cached not in self._found:
            self._found[cached] = self._find(name, arity, at, around)
        return self._found[cached]

    def _find(self, name: str, arity: int, at: At, around: Definition | None) -> str | None:
        first, _, rest = name.partition(".")
        last = f"`{arity}" if arity else ""
        # Nested in the types around the code, or in what those inherit from.
        for definition in self.around(at.path, at.scope):
            for holder in (definition, *self._above(definition)):
                if (key := self._visible(f"{holder.full}.{name}{last}", at.path)) is not None:
                    return key
        spaces = self._spaces(at, around)
        for space in spaces:
            whole = f"{space}.{name}" if space else name
            if (key := self._visible(whole + last, at.path)) is not None:
                return key
        for using in self._usings(at.path):
            if using.alias == first and rest:
                whole = f"{using.name}.{rest}{last}"
                if (key := self._visible(whole, at.path)) is not None:
                    return key
        found = {
            key
            for space in sorted(self.imported(at.path))
            for whole in self._relative(space, spaces)
            if (key := self._visible(f"{whole}.{name}{last}", at.path)) is not None
        }
        return found.pop() if len(found) == 1 else None

    def _spaces(self, at: At, around: Definition | None) -> list[str]:
        """The namespaces around a place, the innermost first; the last one is the global one."""
        if around is not None:
            space = around.note.namespace
        else:
            space = next(iter(self.notes[at.path].namespaces), "")
        parts = space.split(".") if space else []
        return [".".join(parts[:n]) for n in range(len(parts), -1, -1)]

    def _relative(self, space: str, spaces: Sequence[str]) -> list[str]:
        """`using Data;` inside of `namespace Shop` can mean `Shop.Data`."""
        if space in self._namespaces:
            return [space]
        return [w for s in spaces if s and (w := f"{s}.{space}") in self._namespaces][:1] or [space]

    def _above(self, definition: Definition) -> Iterator[Definition]:
        seen = {definition.key}
        waiting = list(self.bases(self.own_type(definition)))
        while waiting and len(seen) < _MAX_BASES:
            base = self.definition(waiting.pop(0))
            if base is not None and base.key not in seen:
                seen.add(base.key)
                yield base
                waiting += self.bases(self.own_type(base))

    def _visible(self, full: str, path: str) -> str | None:
        keys = self._full.get(full)
        if not keys:
            return None
        own = self.assemblies.of(path)
        seen = self.assemblies.seen_from(own)
        found = [key for key in keys if self.definitions[key].assembly in seen]
        here = [key for key in found if self.definitions[key].assembly == own.path]
        return next(iter(here or found), None)

    # --- what a type has -------------------------------------------------------------------------

    def bases(self, of: Type) -> tuple[Type, ...]:
        """What a type names behind its colon, with the type arguments filled in."""
        definition = self.definition(of)
        if definition is None:
            return ()
        if of not in self._bases:
            self._bases[of] = ()  # a type that inherits from itself ends here
            env = self.env_of(of)
            found: dict[Type, None] = {}
            for path, index in definition.parts:
                note = self.notes[path].types[index]
                at = At(path, note.scope, env or self._parameters(note))
                for base in note.bases:
                    found.setdefault(self.resolve(base, at))
            self._bases[of] = tuple(found)
        return self._bases[of]

    def _parameters(self, note: TypeNote) -> Env:
        return tuple((name, Type(name, parameter=True)) for name in note.generics)

    def lineage(self, of: Type) -> Iterator[Type]:
        """A type and everything it inherits from, the nearest first."""
        seen: set[Type] = set()
        waiting = [of]
        while waiting and len(seen) < _MAX_BASES:
            one = waiting.pop(0)
            if one in seen:
                continue
            seen.add(one)
            yield one
            waiting += self.bases(one)

    def is_a(self, of: Type, name: str) -> Type | None:
        """The type of a library with this name that a type is or inherits from."""
        return next((one for one in self.lineage(of) if one.key is None and one.name == name), None)

    def derives(self, of: Type, base: Type) -> bool:
        if base.key is None:
            return any(one.key is None and one.name == base.name for one in self.lineage(of))
        return any(one.key == base.key for one in self.lineage(of))

    def member(self, of: Type, name: str) -> tuple[Value, At] | None:
        """A field or a property of a type, with where it is written."""
        for one in self.lineage(of):
            definition = self.definition(one)
            if definition is not None and name in definition.members:
                value, at = definition.members[name]
                return value, At(at.path, at.scope, self.env_of(one))
        return None

    def methods(self, of: Type, name: str) -> list[Method]:
        """The methods of a name that a type has or inherits, the nearest first. What another one
        overrides or implements is left out."""
        found: dict[tuple[Type | None, ...], Method] = {}
        promised: dict[tuple[Type | None, ...], Method] = {}
        start = self.definition(of)
        for one in self.lineage(of):
            definition = self.definition(one)
            if definition is None or name not in definition.methods:
                continue
            env = self.env_of(one)
            is_promise = definition.note.kind == "interface" and definition is not start
            for key in definition.methods[name]:
                method = Method(key, env)
                (promised if is_promise else found).setdefault(self.asks(method), method)
        if start is not None and start.note.kind == "interface":
            return [*found.values(), *(m for k, m in promised.items() if k not in found)]
        return list((found or promised).values())

    def asks(self, method: Method) -> tuple[Type | None, ...]:
        """The types of the parameters of a method."""
        at = self.body_at(method)
        params = self.note_of(method.key).params
        return tuple(self.resolve(p.type, at) if p.type is not None else None for p in params)

    def body_at(self, method: Method) -> At:
        return At(method.key.path, self.note_of(method.key).scope, method.env)
