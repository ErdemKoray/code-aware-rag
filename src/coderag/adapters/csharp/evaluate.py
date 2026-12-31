"""Which type a value of a C# program has, and which method a call means (S29).

The type of `_service` in `_service.Create()` is that of the field it names, the type of
`repository.Find(1)` what the method returns once its type parameters are filled in. What cannot be
told has no type; nothing is guessed from a name.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from coderag.adapters.csharp import library
from coderag.adapters.csharp.library import (
    DELEGATES,
    DICTIONARIES,
    NUMBERS,
    PRIMITIVES,
    SEQUENCES,
)
from coderag.adapters.csharp.model import (
    ARRAY,
    Await,
    Call,
    Cast,
    Choice,
    Expr,
    Item,
    Items,
    Join,
    Lambda,
    LocalFunction,
    Member,
    Name,
    New,
    Query,
    Text,
    This,
    TypeOf,
    TypeRef,
    Value,
)
from coderag.adapters.csharp.types import At, Env, Method, MethodKey, Type, Types

_STRING = Type("string")
_MAX_DEPTH = 70  # of values that follow from each other


class _TooDeep(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Called:
    """What a call means: a method of the project (the first; others that fit as well follow), or
    why there is none."""

    methods: tuple[Method, ...] = ()
    receiver: Type | None = None  # what it is called on
    extends: bool = False  # an extension method, called like a method of its first argument
    why: str = "unknown"  # a resolution of the contract
    external: str | None = None


@dataclass(frozen=True, slots=True)
class Held:
    """A name that stands for a value."""

    value: Value
    at: At
    local: bool  # of a function, not of a type


class Evaluator:
    def __init__(self, types: Types) -> None:
        self.types = types
        self._typed: dict[tuple[int, At], Type | None] = {}
        self._calls: dict[tuple[int, At], Called] = {}
        self._busy: set[tuple[int, At]] = set()
        self._depth = 0
        self._extensions: dict[str, list[MethodKey]] = defaultdict(list)
        for path, notes in types.notes.items():
            for index, method in enumerate(notes.methods):
                if method.extends is not None:
                    self._extensions[method.name].append(MethodKey(path, index))

    def _limited[T](self, make: Callable[[], T], empty: T) -> T:
        """What `make` gives; `empty` when it leads too far. Only the outermost answers for it, so
        nothing half-known is kept."""
        self._depth += 1
        try:
            if self._depth > _MAX_DEPTH:
                raise _TooDeep
            return make()
        except _TooDeep:
            if self._depth > 1:
                raise
            return empty
        finally:
            self._depth -= 1

    # --- names -----------------------------------------------------------------------------------

    def lookup(self, name: str, at: At) -> Held | LocalFunction | None:
        """What a name stands for: a variable, a parameter, a local function, a field."""
        scopes = self.types.notes[at.path].scopes
        scope: int | None = at.scope
        while scope is not None:
            one = scopes[scope]
            if one.type is not None:
                definition = next(self.types.around(at.path, scope))
                own = self.types.own_type(definition, at.env)
                found = self.types.member(own, name)
                if found is not None:
                    return Held(*found, local=False)
            elif name in one.values:
                value = one.values[name]
                if isinstance(value, LocalFunction):
                    return value
                return Held(value, At(at.path, scope, at.env), local=True)
            scope = one.parent
        for static in self.types.statics(at.path):
            if (found := self.types.member(static, name)) is not None:
                return Held(*found, local=False)
        return None

    def static_type(self, expr: Expr, at: At) -> Type | None:
        """The type an expression names, as `Results` in `Results.Ok()`."""
        parts: list[str] = []
        args: tuple[TypeRef, ...] = ()
        one = expr
        while isinstance(one, Member):
            args = args or one.args
            parts.insert(0, one.name)
            one = one.of
        if not isinstance(one, Name):
            return None
        parts.insert(0, one.name)
        args = args or one.args
        found = self.types.resolve(TypeRef(".".join(parts), args), at)
        if found.key is None and not found.parameter:
            if self.lookup(one.name, at) is not None or not one.name[:1].isupper():
                return None if one.name not in PRIMITIVES else found
        return found

    # --- types of values -------------------------------------------------------------------------

    def type_of(self, expr: Expr, at: At) -> Type | None:
        key = (id(expr), at)
        if key in self._typed:
            return self._typed[key]
        if key in self._busy:
            return None
        self._busy.add(key)
        try:
            found = self._limited(lambda: self._type(expr, at), None)
        finally:
            self._busy.discard(key)
        self._typed[key] = found
        return found

    def _type(self, expr: Expr, at: At) -> Type | None:
        match expr:
            case Name(name):
                held = self.lookup(name, at)
                return self.type_of_value(held) if isinstance(held, Held) else None
            case This(base):
                definition = next(self.types.around(at.path, at.scope), None)
                if definition is None:
                    return None
                own = self.types.own_type(definition, at.env)
                return next(iter(self.types.bases(own)), None) if base else own
            case Member(of, name):
                holder = self.type_of(of, at) or self.static_type(of, at)
                if holder is not None and holder.parameter:
                    bounds = self.types.constraints(holder.name, at) or ()
                    made = (self.type_of_member(self.types.resolve(b, at), name) for b in bounds)
                    return next((one for one in made if one is not None), None)
                return self.type_of_member(holder, name) if holder is not None else None
            case Call():
                return self._type_of_call(expr, at)
            case New(type=TypeRef() as written) | Cast(type=written):
                return self.types.resolve(written, at)
            case Await(of):
                return library.awaited(self.type_of(of, at))
            case Choice(options):
                found = (self.type_of(option, at) for option in options)
                return next((one for one in found if one is not None), None)
            case Text() | Join():
                return _STRING
            case Items(items):
                found = (self.type_of(item, at) for item in items[:3])
                held = next((one for one in found if one is not None), None)
                return Type(ARRAY, (held,)) if held is not None else None
            case Item(of):
                holder = self._as_library(self.type_of(of, at))
                if holder is not None and holder.name in DICTIONARIES and len(holder.args) == 2:
                    return holder.args[1]
                return library.element(holder)
            case Query(scope, selected):
                made = self.type_of(selected, At(at.path, scope, at.env))
                return Type("IQueryable", (made,)) if made is not None else None
        return None

    def type_of_value(self, held: Held) -> Type | None:
        value, at = held.value, held.at
        if value.type is not None:
            return self.types.resolve(value.type, at)
        if value.place is not None:
            return self._type_of_place(at, value.place)
        if value.value is None:
            return None
        inside = At(at.path, value.scope, at.env) if value.scope is not None else at
        found = self.type_of(value.value, inside)
        if not value.each:
            return found
        return library.element(self._as_library(found))

    def type_of_member(self, holder: Type, name: str) -> Type | None:
        found = self.types.member(holder, name)
        if found is not None:
            return self.type_of_value(Held(*found, local=False))
        for one in self.types.lineage(holder):
            if one.key is None and (made := library.member(one, name)) is not None:
                return made
        return None

    def _as_library(self, of: Type | None) -> Type | None:
        """A type as the sequence or the task it is, when it is one of the project's own."""
        if of is None or of.key is None:
            return of
        for one in self.types.lineage(of):
            if one.key is None and one.name in SEQUENCES | DICTIONARIES:
                return one
        return of

    def _type_of_place(self, at: At, place: int) -> Type | None:
        """The type of a parameter of a lambda, from the call the lambda is given to."""
        given = self.types.notes[at.path].scopes[at.scope].given_to
        if given is None:
            return None
        call, scope, position = given
        outside = At(at.path, scope, at.env)
        called = self.called(call, outside)
        if called.methods:
            method = called.methods[0]
            params = self.types.note_of(method.key).params
            index = position + called.extends
            if index >= len(params) or params[index].type is None:
                return None
            wanted = self.types.resolve(params[index].type, self._filled(method, call, outside))
            while wanted.name == "Expression" and wanted.args:
                wanted = wanted.args[0]
            known = wanted.name in DELEGATES and place < len(wanted.args)
            return wanted.args[place] if known else None
        receiver = self._as_library(self.type_of_receiver(call, outside))
        name = call.name
        if name.startswith(("Add", "TryAdd")) and place == 0:
            return Type("IServiceProvider")
        if name == "UseEndpoints":
            return Type("IEndpointRouteBuilder")
        if receiver is not None and receiver.name == "Parallel" and call.arguments:
            over = self._as_library(self.type_of(call.arguments[0].value, outside))
            return library.element(over) if place == 0 else None
        return library.element(receiver) if place == 0 else None

    def type_of_receiver(self, call: Call, at: At) -> Type | None:
        function = call.function
        if not isinstance(function, Member):
            return None
        return self.type_of(function.of, at) or self.static_type(function.of, at)

    def _type_of_call(self, call: Call, at: At) -> Type | None:
        called = self.called(call, at)
        if called.methods:
            method = called.methods[0]
            returned = self.types.note_of(method.key).returned
            if returned is None or returned.name == "void":
                return None
            return self.types.resolve(returned, self._filled(method, call, at))
        types = tuple(self.types.resolve(ref, at) for ref in call.types)
        first = call.arguments[0].value if call.arguments else None
        if not types and isinstance(first, TypeOf):  # GetService(typeof(T))
            types = (self.types.resolve(first.type, at),)
        made = self._returned(first, at) if isinstance(first, Lambda) else None
        given = self.type_of(first, at) if first is not None else None
        receiver = called.receiver
        lineage: Iterable[Type | None] = (None,)
        if receiver is not None:
            lineage = [one for one in self.types.lineage(receiver) if one.key is None] or [None]
        for one in lineage:
            if (found := library.call(one, call.name, types, given, made)) is not None:
                return found
        return None

    def _returned(self, function: Lambda, at: At) -> Type | None:
        for scope, value in self.types.notes[at.path].scopes[function.scope].returns:
            if (found := self.type_of(value, At(at.path, scope, at.env))) is not None:
                return found
        return None

    # --- calls -----------------------------------------------------------------------------------

    def called(self, call: Call, at: At) -> Called:
        key = (id(call), at)
        if key not in self._calls:
            self._calls[key] = self._limited(lambda: self._called(call, at), Called(why="other"))
        return self._calls[key]

    def _called(self, call: Call, at: At) -> Called:
        function = call.function
        if isinstance(function, Name):
            return self._named(function.name, call, at)
        if not isinstance(function, Member):
            return Called(why="other")
        name, of = function.name, function.of
        receiver = self.type_of(of, at)
        if receiver is None and not isinstance(of, This):
            receiver = self.static_type(of, at)
        if receiver is None:
            found = self._extending(name, None, call, at)
            if found:
                return Called(found, None, extends=True)
            if isinstance(of, This):
                return Called(why="super" if of.base else "self")
            chained = isinstance(of, Call | Item | Await | Choice)
            return Called(why="chained" if chained else "instance")
        if receiver.parameter:
            bounds = self.types.constraints(receiver.name, at) or ()
            for bound in bounds:
                found = self._methods(self.types.resolve(bound, at), name, call, at)
                if found:
                    return Called(found, receiver, why="type_parameter")
        elif found := self._methods(receiver, name, call, at):
            return Called(found, receiver)
        if found := self._extending(name, receiver, call, at):
            return Called(found, receiver, extends=True)
        if receiver.parameter:
            return Called(receiver=receiver, why="type_parameter")
        if self.types.member(receiver, name) is not None:
            return Called(receiver=receiver, why="variable")  # a field that holds a function
        outside = next((one for one in self.types.lineage(receiver) if one.key is None), None)
        if outside is not None:
            return Called(receiver=receiver, why="external", external=f"{outside.name}.{name}")
        if isinstance(of, This):
            return Called(receiver=receiver, why="super" if of.base else "self")
        return Called(receiver=receiver, why="unknown")

    def _named(self, name: str, call: Call, at: At) -> Called:
        """A call without anything in front of it."""
        held = self.lookup(name, at)
        if isinstance(held, LocalFunction):
            return Called((Method(MethodKey(at.path, held.method), at.env),))
        if held is not None and held.local:
            return Called(why="local")
        inherits = False
        for definition in self.types.around(at.path, at.scope):
            own = self.types.own_type(definition, at.env)
            if found := self._methods(own, name, call, at):
                return Called(found, own)
            inherits |= any(one.key is None for one in self.types.lineage(own))
        for static in self.types.statics(at.path):
            if found := self._methods(static, name, call, at):
                return Called(found, static)
        if held is not None:
            return Called(why="variable")
        if name == "nameof":
            return Called(why="builtin")
        around = next(self.types.around(at.path, at.scope), None)
        own_type = self.types.own_type(around, at.env) if around is not None else None
        return Called(receiver=own_type, why="self" if inherits else "unknown")

    def _methods(self, of: Type, name: str, call: Call, at: At) -> tuple[Method, ...]:
        return self._fitting(self.types.methods(of, name), call, at, None)

    def _extending(
        self, name: str, receiver: Type | None, call: Call, at: At
    ) -> tuple[Method, ...]:
        """The extension methods in sight that can be called on a type."""
        if name not in self._extensions:
            return ()
        imported = self.types.imported(at.path)
        spaces = set(self.types.notes[at.path].namespaces)
        found = []
        for key in self._extensions[name]:
            note = self.types.note_of(key)
            if note.type is None:
                continue
            definition = self.types.definitions[self.types.key_of(key.path, note.type)]
            space = definition.note.namespace
            near = (
                not space
                or space in imported
                or any(one == space or one.startswith(f"{space}.") for one in spaces)
            )
            if near and self.types.sees(at.path, definition):
                found.append(Method(key))
        return self._fitting(found, call, at, (receiver,))

    def _fitting(
        self,
        methods: Sequence[Method],
        call: Call,
        at: At,
        before: tuple[Type | None] | None,
    ) -> tuple[Method, ...]:
        """The methods that can take the arguments of a call, the best first; one when it is clear.
        `before` is what an extension method is called on."""
        fits: list[tuple[int, int, Method]] = []
        offset = 1 if before is not None else 0
        names = [argument.name for argument in call.arguments]
        for order, method in enumerate(methods):
            note = self.types.note_of(method.key)
            params = note.params[offset:]
            needed = sum(not p.optional and not p.many for p in params)
            if len(names) < needed or (
                len(names) > len(params) and not (params and params[-1].many)
            ):
                continue
            if any(name is not None and name not in {p.name for p in params} for name in names):
                continue
            if call.types and len(call.types) != len(note.generics):
                continue
            inside = self.types.body_at(method)
            score, possible = 0, True
            if before is not None and note.params[0].type is not None:
                same = self._fits(before[0], self.types.resolve(note.params[0].type, inside))
                possible, score = same > 0, same
            if len(methods) > 1 or before is not None:
                for position, argument in enumerate(call.arguments):
                    param = next((p for p in params if p.name == argument.name), None)
                    if param is None:
                        param = params[min(position, len(params) - 1)]
                    if param.type is None or param.many:
                        continue
                    wanted = self.types.resolve(param.type, inside)
                    if isinstance(argument.value, Lambda):
                        same = 0 if wanted.name in PRIMITIVES or wanted.key else 1
                        if wanted.key and "Delegate" in wanted.name:
                            same = 1
                    else:
                        same = self._fits(self.type_of(argument.value, at), wanted)
                    possible, score = possible and same > 0, score + same
            if possible:
                extra = len(params) - len(names)
                fits.append((-score * 10 + extra, order, method))
        fits.sort(key=lambda item: item[:2])
        best = [method for score, _, method in fits if score == fits[0][0]]
        return tuple(best)

    def _fits(self, given: Type | None, wanted: Type) -> int:
        """0: a value of this type cannot be passed there; 2: it is that type; 1: it may be."""
        if given is None or given.name == "?" or given.parameter or wanted.parameter:
            return 1
        if given.key is not None and given.key == wanted.key:
            return 2
        if wanted.key is not None:
            if given.key is None:
                return 0 if given.name in PRIMITIVES or given.name in SEQUENCES else 1
            return 1 if self.types.derives(given, wanted) else 0
        if wanted.name in ("object", "dynamic"):
            return 1
        if given.key is None and given.name == wanted.name:
            if len(given.args) == len(wanted.args) and all(
                self._fits(a, b) for a, b in zip(given.args, wanted.args, strict=True)
            ):
                return 2
            return 0 if given.args and wanted.args else 1
        if wanted.name in PRIMITIVES:
            if given.name in DELEGATES:
                return 0
            both = given.name in NUMBERS and wanted.name in NUMBERS
            return 1 if both or (given.key is None and given.name not in PRIMITIVES) else 0
        if given.key is not None:
            if self.types.is_a(given, wanted.name) is not None:
                return 1
            definition = self.types.definition(given)
            closed = all(one.key is not None for one in self.types.lineage(given))
            return 0 if closed and definition is not None else 1
        if DELEGATES & {given.name, wanted.name}:
            return 0  # the one is a function and the other is not
        if given.name in PRIMITIVES:
            return 0 if wanted.name in SEQUENCES and given.name.lower() != "string" else 1
        first, second = library.element(given), library.element(wanted)
        if first is not None and second is not None:
            return self._fits(first, second) and 1
        return 1

    # --- type parameters -------------------------------------------------------------------------

    def _filled(self, method: Method, call: Call, at: At) -> At:
        """The inside of a method as one call of it sees it: with its type parameters filled in."""
        note = self.types.note_of(method.key)
        inside = self.types.body_at(method)
        if not note.generics:
            return inside
        return At(inside.path, inside.scope, self.env_of_call(method, call, at))

    def env_of_call(self, method: Method, call: Call, at: At) -> Env:
        """What the type parameters of a method and of its type stand for in one call."""
        note = self.types.note_of(method.key)
        if not note.generics:
            return method.env
        if call.types:
            given = [self.types.resolve(ref, at) for ref in call.types]
            return (*method.env, *zip(note.generics, given, strict=False))
        found: dict[str, Type] = {}
        arguments: list[Expr | None] = [argument.value for argument in call.arguments]
        types = [self.type_of(a, at) if a is not None else None for a in arguments]
        if note.extends is not None and isinstance(call.function, Member):
            if len(arguments) < len(note.params) or not self._is_static(call.function.of, at):
                arguments.insert(0, None)
                types.insert(0, self.type_of(call.function.of, at))
        for param, argument, of in zip(note.params, arguments, types, strict=False):
            if param.type is None:
                continue
            wanted = param.type
            if isinstance(argument, Lambda):
                while wanted.name == "Expression" and wanted.args:
                    wanted = wanted.args[0]
                if wanted.name == "Func" and wanted.args:
                    made = self._returned(argument, at)
                    self._match(wanted.args[-1], made, note.generics, found)
            else:
                self._match(wanted, of, note.generics, found)
        filled = [(n, found.get(n, Type(n, parameter=True))) for n in note.generics]
        return (*method.env, *filled)

    def _is_static(self, expr: Expr, at: At) -> bool:
        return self.type_of(expr, at) is None and self.static_type(expr, at) is not None

    def _match(
        self, ref: TypeRef, given: Type | None, names: Sequence[str], found: dict[str, Type]
    ) -> None:
        if given is None or given.name == "?":
            return
        if ref.name in names and not ref.args:
            found.setdefault(ref.name, given)
            return
        if not ref.args:
            return
        simple = ref.name.rpartition(".")[2]
        for one in self.types.lineage(given):
            if one.name == simple and len(one.args) == len(ref.args):
                for inner, arg in zip(ref.args, one.args, strict=True):
                    self._match(inner, arg, names, found)
                return
        held = library.element(self._as_library(given))
        if held is not None and simple in SEQUENCES and len(ref.args) == 1:
            self._match(ref.args[0], held, names, found)
        elif simple in ("Task", "ValueTask") and given.name not in ("Task", "ValueTask"):
            self._match(ref.args[0], given, names, found)
