"""The endpoints of ASP.NET Core: actions of controllers and `Map...` calls (S29).

The address of an endpoint is put together from several places: the route of the controller, which
can be inherited, or the groups a `MapGet` is called on, which can be made in another file and
passed in. So all of them are found when the project is linked. A part that the code does not say
is left out, and the endpoint says so (`prefix_complete`, `open`); addresses of which only one is
real are candidates of one endpoint.
"""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from itertools import product
from typing import Any

from coderag.adapters.contract import Extraction
from coderag.adapters.csharp.evaluate import Called, Held
from coderag.adapters.csharp.link import CSharpLinker
from coderag.adapters.csharp.model import (
    Argument,
    Attribute,
    Await,
    Call,
    Cast,
    Choice,
    Expr,
    Items,
    Join,
    Lambda,
    LocalFunction,
    Member,
    MethodNote,
    Name,
    Site,
    Text,
    This,
    TypeOf,
)
from coderag.adapters.csharp.services import location
from coderag.adapters.csharp.types import At, Definition, Method, MethodKey, Type
from coderag.adapters.records import (
    Concept,
    Confidence,
    Endpoint,
    Fact,
    Location,
    Ref,
    UrlPath,
)

CONVENTIONAL = "conventional"  # reached through a pattern such as "{controller}/{action}"
COMPUTED = "computed"  # a part of the address is not written in the code
UNCALLED = "uncalled"  # nothing in the project calls the method that maps it
PREFIX = "prefix"  # what it is mapped on is not known
LAMBDA = "lambda"  # the name of a handler written in place

_VERBS = {f"Http{verb.capitalize()}": verb for verb in "GET POST PUT PATCH DELETE HEAD".split()}
_VERBS["HttpOptions"] = "OPTIONS"
_MAPS = {f"Map{verb.capitalize()}": verb for verb in "GET POST PUT PATCH DELETE".split()}
_ROOTS = frozenset({"WebApplication", "IApplicationBuilder", "IHost"})
_BUILDERS = _ROOTS | {
    "IEndpointRouteBuilder",
    "RouteGroupBuilder",
    "IVersionedEndpointRouteBuilder",
}
_MODULES = frozenset({"ICarterModule", "CarterModule"})  # called by a library
_MAX_FRAMES = 60
_MAX_DEPTH = 12


@dataclass(frozen=True, slots=True)
class Said:
    """What a string can be; `open` when it is not all known."""

    values: tuple[str, ...]
    open: str | None = None

    def then(self, other: "Said") -> "Said":
        joined = tuple(dict.fromkeys(a + b for a, b in product(self.values, other.values)))
        return Said(joined[:_MAX_FRAMES], self.open or other.open)


@dataclass(frozen=True, slots=True)
class Frame:
    """One call of a method, inside of one call of the method it is written in."""

    method: MethodKey
    call: Call
    at: At
    extends: bool
    outer: "Frame | None"
    why: str | None = None  # why it is not known what the method is called with


@dataclass(frozen=True, slots=True)
class _Caller:
    path: str
    site: Site
    called: Called
    promised: bool  # it calls what the method implements


@dataclass(slots=True)
class _Found:
    """The endpoints of one place, before those that are only candidates are told apart."""

    place: Location
    owner: str
    method: str
    handler: Ref
    group: Ref | None
    derived: tuple[str, ...]
    paths: dict[str, None] = field(default_factory=dict)
    open: str | None = None
    known: bool = True


def joined(*parts: str) -> str:
    """Parts of an address with exactly one slash between them."""
    return "/" + "/".join(part for one in parts for part in one.strip().split("/") if part)


class EndpointsExtractor:
    name = "aspnet"
    version = 1
    capabilities = frozenset({Concept.ENDPOINT})

    def extract(self, file: Any) -> Extraction:
        return Extraction()

    def link(self, linker: CSharpLinker) -> Iterator[Fact]:
        routes = _Routes(linker)
        for found in (*_Controllers(linker, routes).endpoints(), *routes.mapped()):
            yield _endpoint(found)


def _endpoint(found: _Found) -> Endpoint:
    paths = [UrlPath.of(path) for path in found.paths]
    first, others = paths[0], tuple(paths[1:])
    complete = found.known and found.open in (None, CONVENTIONAL)
    return Endpoint(
        location=found.place,
        framework=EndpointsExtractor.name,
        confidence=Confidence.HIGH if found.open is None and not others else Confidence.LOW,
        owner=found.owner,
        derived_from=tuple(dict.fromkeys(found.derived)) or (found.owner,),
        method=found.method,
        path=first,
        handler=found.handler,
        group=found.group,
        prefix_complete=complete,
        candidates=others,
        open=found.open,
    )


# --- strings and builders ------------------------------------------------------------------------


class _Routes:
    """Follows strings and route builders through the calls of a project."""

    def __init__(self, linker: CSharpLinker) -> None:
        self._linker = linker
        self._types = linker.types
        self._evaluator = linker.evaluator

    # --- who calls what --------------------------------------------------------------------------

    @cached_property
    def _callers(self) -> dict[MethodKey, list[_Caller]]:
        found: dict[MethodKey, list[_Caller]] = defaultdict(list)
        for path, site, at in self._linker.sites():
            if not isinstance(site.expr, Call):
                continue
            called = self._evaluator.called(site.expr, at)
            if not called.methods:
                continue
            method = called.methods[0]
            found[method.key].append(_Caller(path, site, called, False))
            if called.receiver is None or called.extends:
                continue
            for one in self._promised(method, called.receiver, path):
                found[one.key].append(_Caller(path, site, called, True))
        return found

    def _promised(self, method: Method, receiver: Type, path: str) -> Sequence[Method]:
        """The methods behind one of an interface, also behind a static one (`T.Map(app)`)."""
        if receiver.parameter:
            note = self._types.note_of(method.key)
            if note.type is None:
                return ()
            key = self._types.key_of(method.key.path, note.type)
            of = self._types.own_type(self._types.definitions[key])
            made = (self._linker.implementing(heir, method) for heir in self._linker.heirs(of))
            return [one for one in made if one is not None]
        return self._linker.running(method, receiver, path).methods

    def frames(self, path: str, scope: int, depth: int = 0) -> list[Frame | None]:
        """The ways the code of a scope is reached; None for code that runs on its own."""
        index = self._types.method_around(path, scope)
        if index is None or depth > _MAX_DEPTH:
            return [None]
        key = MethodKey(path, index)
        callers = self._callers.get(key, ())
        in_tests = self._linker.in_tests(path)
        found: list[Frame | None] = []
        for caller in callers:
            if self._linker.in_tests(caller.path) and not in_tests:
                continue
            call = caller.site.expr
            assert isinstance(call, Call)
            at = At(caller.path, caller.site.scope)
            for outer in self.frames(caller.path, caller.site.scope, depth + 1):
                if outer is not None and _loops(outer, key):
                    continue
                if not self._is_meant(key, caller, outer):
                    continue
                found.append(Frame(key, call, at, caller.called.extends, outer))
        return found[:_MAX_FRAMES] or [None]

    def _is_meant(self, key: MethodKey, caller: _Caller, outer: Frame | None) -> bool:
        """Whether `T.Map(app)` calls this method when it is reached this way."""
        receiver = caller.called.receiver
        if not caller.promised or receiver is None or not receiver.parameter or outer is None:
            return True
        inside = self._types.note_of(outer.method)
        if receiver.name not in inside.generics:
            return True
        env = dict(self._evaluator.env_of_call(Method(outer.method), outer.call, outer.at))
        stands_for = env.get(receiver.name)
        if stands_for is None or stands_for.key is None:
            return True
        note = self._types.note_of(key)
        assert note.type is not None
        holder = self._types.key_of(key.path, note.type)
        return any(one.key == holder for one in self._types.lineage(stands_for))

    def argument(self, name: str, at: At, frame: Frame | None) -> tuple[Expr, At] | None:
        """What a parameter of the method around a place is given in a call of it."""
        if frame is None or self._types.method_around(at.path, at.scope) != frame.method.index:
            return None
        if at.path != frame.method.path:
            return None
        params = self._types.note_of(frame.method).params
        position = next((i for i, param in enumerate(params) if param.name == name), None)
        if position is None:
            return None
        if frame.extends:
            if position == 0:
                function = frame.call.function
                return (function.of, frame.at) if isinstance(function, Member) else None
            position -= 1
        for argument in frame.call.arguments:
            if argument.name == name:
                return argument.value, frame.at
        given = frame.call.arguments
        if position < len(given) and given[position].name is None:
            return given[position].value, frame.at
        default = next((param.default for param in params if param.name == name), None)
        return (default, At(at.path, 0)) if default is not None else None

    # --- strings ---------------------------------------------------------------------------------

    def text(self, expr: Expr, at: At, frame: Frame | None, depth: int = 0) -> Said:
        """What a string is; a part that cannot be told is a variable of the address."""
        unknown = Said(("{unknown}",), COMPUTED)
        if depth > _MAX_DEPTH:
            return unknown
        match expr:
            case Text(value):
                return Said((value,))
            case Join(parts):
                said = Said(("",))
                for part in parts:
                    said = said.then(self.text(part, at, frame, depth + 1))
                return said
            case Choice(options):
                found = [self.text(option, at, frame, depth + 1) for option in options]
                values = [v for one in found if one.open is None for v in one.values]
                if not values:
                    return unknown
                is_open = any(one.open for one in found)
                return Said(tuple(dict.fromkeys(values)), COMPUTED if is_open else None)
            case Cast(_, of) | Await(of):
                return self.text(of, at, frame, depth + 1)
            case Name() | Member():
                of_type = self._name_of_type(expr, at, frame) if isinstance(expr, Member) else None
                if of_type is not None:
                    return Said((of_type,))
                return self._named_text(expr, at, frame, depth) or unknown
            case Call():
                return self._called_text(expr, at, frame, depth) or unknown
        return unknown

    def _name_of_type(self, expr: Member, at: At, frame: Frame | None) -> str | None:
        """`typeof(T).Name` and `group.GetType().Name`."""
        if expr.name != "Name":
            return None
        of = expr.of
        found: Type | None = None
        if isinstance(of, TypeOf):
            found = self._types.resolve(of.type, at)
            if found.parameter and frame is not None:
                env = dict(self._evaluator.env_of_call(Method(frame.method), frame.call, frame.at))
                found = env.get(found.name, found)
        elif isinstance(of, Call) and isinstance(of.function, Member) and of.name == "GetType":
            value: Expr = of.function.of
            while isinstance(value, Name) and frame is not None:
                given = self.argument(value.name, at, frame)
                if given is None:
                    break
                (value, at), frame = given, frame.outer
            found = self._evaluator.type_of(value, at)
        return found.name if found is not None and not found.parameter else None

    def _held(self, expr: Name | Member, at: At) -> Held | None:
        if isinstance(expr, Name):
            held = self._evaluator.lookup(expr.name, at)
            return held if isinstance(held, Held) else None
        of = self._evaluator.type_of(expr.of, at) or self._evaluator.static_type(expr.of, at)
        found = self._types.member(of, expr.name) if of is not None else None
        return Held(*found, local=False) if found is not None else None

    def _named_text(
        self, expr: Name | Member, at: At, frame: Frame | None, depth: int
    ) -> Said | None:
        held = self._held(expr, at)
        if held is None:
            return None
        if held.local and isinstance(expr, Name):
            given = self.argument(expr.name, at, frame)
            if given is not None and frame is not None:
                return self.text(*given, frame.outer, depth + 1)
        if held.value.value is None:
            return None
        scope = held.value.scope if held.value.scope is not None else held.at.scope
        inside = At(held.at.path, scope, held.at.env)
        return self.text(held.value.value, inside, frame if held.local else None, depth + 1)

    def _called_text(self, expr: Call, at: At, frame: Frame | None, depth: int) -> Said | None:
        if expr.name == "nameof" and expr.arguments:
            named = expr.arguments[0].value
            return Said((named.name,)) if isinstance(named, Name | Member) else None
        called = self._evaluator.called(expr, at)
        if not called.methods:
            if expr.name in ("ToString", "Trim") and isinstance(expr.function, Member):
                return self.text(expr.function.of, at, frame, depth + 1)
            if expr.name in ("ToLower", "ToLowerInvariant") and isinstance(expr.function, Member):
                said = self.text(expr.function.of, at, frame, depth + 1)
                return Said(tuple(value.lower() for value in said.values), said.open)
            return None
        method = called.methods[0]
        inner = Frame(method.key, expr, at, called.extends, frame)
        found = [
            self.text(value, At(method.key.path, scope, method.env), inner, depth + 1)
            for scope, value in self._types.note_of(method.key).returns
        ]
        values = dict.fromkeys(v for one in found if one.open is None for v in one.values)
        if not values:
            return None
        return Said(tuple(values), next((one.open for one in found if one.open), None))

    # --- prefixes --------------------------------------------------------------------------------

    def prefix(self, expr: Expr, at: At, frame: Frame | None, depth: int = 0) -> Said:
        """The address that is already said by what something is mapped on."""
        if depth > 3 * _MAX_DEPTH:
            return Said(("",), PREFIX)
        match expr:
            case Await(of) | Cast(_, of):
                return self.prefix(of, at, frame, depth + 1)
            case Choice(options):
                found = [self.prefix(option, at, frame, depth + 1) for option in options]
                values = tuple(dict.fromkeys(v for one in found for v in one.values))
                return Said(values, next((one.open for one in found if one.open), None))
            case Call():
                return self._called_prefix(expr, at, frame, depth)
            case Name() | Member():
                return self._named_prefix(expr, at, frame, depth)
            case This():
                return Said(("",))
        return Said(("",), PREFIX)

    def _called_prefix(self, expr: Call, at: At, frame: Frame | None, depth: int) -> Said:
        called = self._evaluator.called(expr, at)
        if called.methods:
            method = called.methods[0]
            inner = Frame(method.key, expr, at, called.extends, frame)
            returns = self._types.note_of(method.key).returns
            for scope, value in returns:
                return self.prefix(value, At(method.key.path, scope, method.env), inner, depth + 1)
        if not isinstance(expr.function, Member):
            return Said(("",), PREFIX)
        of = self._evaluator.type_of(expr, at)
        if of is not None and of.name in _ROOTS:
            return Said(("",))
        before = self.prefix(expr.function.of, at, frame, depth + 1)
        if expr.name == "MapGroup" and expr.arguments:
            own = self.text(expr.arguments[0].value, at, frame)
            return Said(("/",)).then(before).then(Said(("/",))).then(own)
        return before

    def _named_prefix(self, expr: Name | Member, at: At, frame: Frame | None, depth: int) -> Said:
        held = self._held(expr, at)
        if held is None:
            of = self._evaluator.type_of(expr, at)
            return Said(("",), None if of is not None and of.name in _ROOTS else PREFIX)
        value = held.value
        if held.local and isinstance(expr, Name):
            given = self.argument(expr.name, at, frame)
            if given is not None and frame is not None:
                return self.prefix(*given, frame.outer, depth + 1)
            scope = self._types.notes[held.at.path].scopes[held.at.scope]
            if scope.given_to is not None and value.value is None:  # UseEndpoints(e => ...)
                call, around, _ = scope.given_to
                if isinstance(call.function, Member):
                    outside = At(held.at.path, around, held.at.env)
                    return self.prefix(call.function.of, outside, frame, depth + 1)
        if value.value is not None:
            scope_of_value = value.scope if value.scope is not None else held.at.scope
            inside = At(held.at.path, scope_of_value, held.at.env)
            return self.prefix(value.value, inside, frame if held.local else None, depth + 1)
        of = self._evaluator.type_of_value(held)
        if of is not None and of.name in _ROOTS:
            return Said(("",))
        if held.local and self._is_module(at):
            return Said(("",))
        return Said(("",), UNCALLED if held.local else PREFIX)

    def _is_module(self, at: At) -> bool:
        """Whether a library calls the method, as it does those of a module of Carter."""
        around = next(self._types.around(at.path, at.scope), None)
        lineage = self._types.lineage(self._types.own_type(around)) if around is not None else ()
        return any(one.key is None and one.name in _MODULES for one in lineage)

    # --- Map... ----------------------------------------------------------------------------------

    def mapped(self) -> Iterator[_Found]:
        for path, site, at in self._linker.sites():
            call = site.expr
            if not isinstance(call, Call) or not isinstance(call.function, Member):
                continue
            if call.name not in _MAPS and call.name not in ("Map", "MapMethods"):
                continue
            called = self._evaluator.called(call, at)
            if called.methods or not self._is_builder(called, call):
                continue
            given = _given(call.arguments, call.name == "MapMethods")
            if given is not None:
                yield from self._map(path, site, at, given)

    def _is_builder(self, called: Called, call: Call) -> bool:
        if called.receiver is not None:
            return any(one.name in _BUILDERS for one in self._types.lineage(called.receiver))
        first = call.arguments[0].value if call.arguments else None
        return call.name != "Map" and len(call.arguments) >= 2 and not isinstance(first, Lambda)

    def _map(
        self, path: str, site: Site, at: At, given: tuple[Expr, Expr | None, Expr]
    ) -> Iterator[_Found]:
        call = site.expr
        assert isinstance(call, Call) and isinstance(call.function, Member)
        pattern, verbs, handler = given
        found: dict[tuple[str, str, Location], _Found] = {}
        for frame in self.frames(path, site.scope):
            before = self.prefix(call.function.of, at, frame)
            route = self.text(pattern, at, frame)
            paths = {joined(a, b): None for a, b in product(before.values, route.values)}
            ref, sources, given_by = self._handler(handler, at, frame)
            place, owner = location(path, site), site.owner
            if given_by is not None and (outside := self._sites.get(id(given_by.call))) is not None:
                # A wrapper of the project maps it: the endpoint is where its handler is named.
                place, owner = location(*outside), outside[1].owner
            for method in self._verbs(call.name, verbs, at, frame):
                # Two calls of the method around it that give two addresses are two endpoints; the
                # values one call can have are candidates of one.
                one = _Found(
                    place,
                    owner,
                    method,
                    ref,
                    None,
                    tuple(dict.fromkeys((*sources, *self._through(frame), owner))),
                    paths,
                    before.open or route.open,
                    before.open is None,
                )
                found.setdefault((method, "|".join(paths), place), one)
        yield from found.values()

    def _through(self, frame: Frame | None) -> Iterator[str]:
        """The methods that call the one that maps it."""
        while frame is not None:
            index = self._types.method_around(frame.at.path, frame.at.scope)
            if index is not None:
                yield self._linker.method_symbol(MethodKey(frame.at.path, index))
            frame = frame.outer

    def _verbs(self, name: str, verbs: Expr | None, at: At, frame: Frame | None) -> list[str]:
        if name in _MAPS:
            return [_MAPS[name]]
        if verbs is None:
            return ["ANY"]
        held = self._evaluator.lookup(verbs.name, at) if isinstance(verbs, Name) else None
        if isinstance(held, Held) and held.value.value is not None:
            verbs, at = held.value.value, held.at
        items = verbs.items if isinstance(verbs, Items) else (verbs,)
        found = [self._verb(item, at, frame) for item in items]
        return [verb for verb in dict.fromkeys(found) if verb is not None] or ["ANY"]

    def _verb(self, item: Expr, at: At, frame: Frame | None) -> str | None:
        if isinstance(item, Member) and item.of in (Name("HttpMethods"), Name("HttpMethod")):
            return item.name.upper()
        said = self.text(item, at, frame)
        return said.values[0].upper() if said.open is None else None

    @cached_property
    def _sites(self) -> dict[int, tuple[str, Site]]:
        return {id(site.expr): (path, site) for path, site, _ in self._linker.sites()}

    def _handler(
        self, expr: Expr, at: At, frame: Frame | None
    ) -> tuple[Ref, tuple[str, ...], Frame | None]:
        """What answers: a method given by its name, or a function written in place; and the call
        that passes it on, when it comes from outside."""
        given_by = None
        for _ in range(_MAX_DEPTH):
            if isinstance(expr, Cast):
                expr = expr.of
                continue
            if not isinstance(expr, Name):
                break
            given = self.argument(expr.name, at, frame)
            if given is not None and frame is not None:
                (expr, at), given_by, frame = given, frame, frame.outer
                continue
            held = self._evaluator.lookup(expr.name, at)
            if isinstance(held, Held) and held.local and held.value.value is not None:
                expr, at = held.value.value, held.at
                continue
            break
        return (*self._answer(expr, at), given_by)

    def _answer(self, expr: Expr, at: At) -> tuple[Ref, tuple[str, ...]]:
        if isinstance(expr, Name):
            local = self._evaluator.lookup(expr.name, at)
            if isinstance(local, LocalFunction):
                note = self._linker.notes[at.path].methods[local.method]
                if note.own:
                    return Ref(expr.name, "symbol", note.symbol), (note.symbol,)
                return Ref(expr.name, "local"), ()
            for definition in self._types.around(at.path, at.scope):
                own = self._types.own_type(definition, at.env)
                if methods := self._types.methods(own, expr.name):
                    return self._to(expr.name, methods)
            for static in self._types.statics(at.path):
                if methods := self._types.methods(static, expr.name):
                    return self._to(expr.name, methods)
            return Ref(expr.name, "unknown"), ()
        if isinstance(expr, Member):
            of = self._evaluator.type_of(expr.of, at) or self._evaluator.static_type(expr.of, at)
            if of is not None and (methods := self._types.methods(of, expr.name)):
                return self._to(expr.name, methods)
            return Ref(
                expr.name, "external" if of is not None and of.key is None else "unknown"
            ), ()
        if isinstance(expr, Lambda):
            return Ref(LAMBDA, "expression"), ()
        return Ref(LAMBDA if isinstance(expr, Call) else "handler", "expression"), ()

    def _to(self, name: str, methods: Sequence[Method]) -> tuple[Ref, tuple[str, ...]]:
        ids = list(dict.fromkeys(self._linker.method_symbol(method) for method in methods))
        others = tuple(ids[1:])
        ref = Ref(name, "symbol", ids[0], candidates=others, through="overload" if others else None)
        return ref, (ids[0],)


def _loops(frame: Frame | None, method: MethodKey) -> bool:
    while frame is not None:
        if frame.method == method:
            return True
        frame = frame.outer
    return False


def _given(arguments: Sequence[Argument], has_verbs: bool) -> tuple[Expr, Expr | None, Expr] | None:
    """(pattern, methods, handler) of a `Map...` call."""
    by_name = {argument.name: argument.value for argument in arguments if argument.name}
    rest = [argument.value for argument in arguments if not argument.name]

    def take(name: str) -> Expr | None:
        return by_name[name] if name in by_name else rest.pop(0) if rest else None

    pattern = take("pattern")
    verbs = take("httpMethods") if has_verbs else None
    handler = take("handler") or by_name.get("requestDelegate")
    if pattern is None or handler is None:
        return None
    return pattern, verbs, handler


# --- controllers ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Selector:
    """One attribute of an action that says how it is reached."""

    methods: tuple[str, ...]  # empty: a [Route], which leaves the method open
    template: Said | None
    line: int


class _Controllers:
    def __init__(self, linker: CSharpLinker, routes: _Routes) -> None:
        self._linker, self._types, self._routes = linker, linker.types, routes

    def endpoints(self) -> Iterator[_Found]:
        for definition in self._types.definitions.values():
            if self._is_controller(definition):
                yield from self._of(definition)

    def _attributes(self, definition: Definition) -> list[tuple[Attribute, At]]:
        return [
            (attribute, At(path, self._linker.notes[path].types[index].scope))
            for path, index in definition.parts
            for attribute in self._linker.notes[path].types[index].attributes
        ]

    def _lineage(self, definition: Definition) -> list[tuple[Type, Definition]]:
        own = self._types.own_type(definition)
        found = ((one, self._types.definition(one)) for one in self._types.lineage(own))
        return [(one, of) for one, of in found if of is not None and of.note.kind == "class"]

    def _is_controller(self, definition: Definition) -> bool:
        note = definition.note
        said = {m for p, i in definition.parts for m in self._linker.notes[p].types[i].modifiers}
        if note.kind != "class" or {"abstract", "static"} & said or note.generics:
            return False
        marks = {
            attribute.name
            for _, of in self._lineage(definition)
            for attribute, _ in self._attributes(of)
        }
        if "NonController" in marks:
            return False
        if marks & {"ApiController", "Controller"}:
            return True
        own = self._types.own_type(definition)
        if any(
            one.key is None and one.name in ("Controller", "ControllerBase")
            for one in self._types.lineage(own)
        ):
            return True
        outside = any(one.key is None for one in self._types.lineage(own))
        return note.name.endswith("Controller") and (outside or bool(marks & {"Route"}))

    def _of(self, definition: Definition) -> Iterator[_Found]:
        area, bases = None, None
        for _, of in self._lineage(definition):
            attributes = self._attributes(of)
            if bases is None:
                routes = [(a, at) for a, at in attributes if a.name == "Route"]
                bases = [self._template(a, at) or Said(("",)) for a, at in routes] or None
            for attribute, at in attributes:
                if attribute.name == "Area" and area is None and attribute.arguments:
                    area = self._routes.text(attribute.arguments[0].value, at, None).values[0]
        tokens = {
            "controller": definition.note.name.removesuffix("Controller"),
            "area": area or "",
        }
        for method in self._actions(definition):
            yield from self._action(definition, method, bases or [], tokens)

    def _actions(self, definition: Definition) -> list[Method]:
        found = []
        own = self._types.own_type(definition)
        names = dict.fromkeys(name for _, of in self._lineage(definition) for name in of.methods)
        for name in names:
            for method in self._types.methods(own, name):
                note = self._types.note_of(method.key)
                if "public" not in note.modifiers or {"static", "abstract"} & set(note.modifiers):
                    continue
                if note.generics or note.name.startswith((".", "~")) or name == "Dispose":
                    continue
                if any(attribute.name == "NonAction" for attribute in note.attributes):
                    continue
                if self._is_of_the_library(definition, method, note):
                    continue
                found.append(method)
        return found

    def _is_of_the_library(self, definition: Definition, method: Method, note: MethodNote) -> bool:
        """Whether a method overrides one of `Controller` itself: OnActionExecuting is no action."""
        if "override" not in note.modifiers or self._selectors(method, note):
            return False
        same = [
            key
            for _, of in self._lineage(definition)
            for key in of.methods.get(note.name, ())
            if "override" not in self._types.note_of(key).modifiers
        ]
        return not same

    def _said_by(self, definition: Definition, method: Method) -> tuple[Method, MethodNote]:
        """The method whose attributes count: an override without any has those of its base."""
        note = self._types.note_of(method.key)
        if "override" not in note.modifiers or self._selectors(method, note):
            return method, note
        for one, _ in self._lineage(definition):
            for other in self._types.methods(one, note.name):
                said = self._types.note_of(other.key)
                same = len(said.params) == len(note.params) and other.key != method.key
                if same and self._selectors(other, said):
                    return other, said
        return method, note

    def _template(self, attribute: Attribute, at: At) -> Said | None:
        for argument in attribute.arguments:
            if argument.name in (None, "template", "Template"):
                value = argument.value
                if isinstance(value, Name) and value.name == "null":
                    return None
                return self._routes.text(value, at, None)
        return None

    def _selectors(self, method: Method, note: MethodNote) -> list[_Selector]:
        at = self._types.body_at(method)
        found = []
        for attribute in note.attributes:
            if attribute.name in _VERBS:
                template = self._template(attribute, at)
                found.append(_Selector((_VERBS[attribute.name],), template, attribute.first_line))
            elif attribute.name == "Route":
                found.append(_Selector((), self._template(attribute, at), attribute.first_line))
            elif attribute.name == "AcceptVerbs":
                verbs, route = [], None
                for argument in attribute.arguments:
                    if argument.name == "Route":
                        route = self._routes.text(argument.value, at, None)
                    elif argument.name is None:
                        said = self._routes.text(argument.value, at, None)
                        verbs += [value.upper() for value in said.values]
                found.append(_Selector(tuple(verbs), route, attribute.first_line))
        return found

    def _action(
        self,
        definition: Definition,
        method: Method,
        bases: Sequence[Said],
        tokens: dict[str, str],
    ) -> Iterator[_Found]:
        holder, said = self._said_by(definition, method)
        selectors = self._selectors(holder, said)
        symbol = self._linker.method_symbol(method)
        handler = Ref(self._types.note_of(method.key).name, "symbol", symbol)
        group = Ref(definition.note.name, "symbol", definition.symbol)
        owner = self._linker.method_symbol(holder)
        name = said.name.removesuffix("Async") or said.name
        for attribute in said.attributes:
            if attribute.name == "ActionName" and attribute.arguments:
                name = self._routes.text(
                    attribute.arguments[0].value, At(holder.key.path, said.scope), None
                ).values[0]
        tokens = {**tokens, "action": name}

        def found(verb: str, line: int) -> _Found:
            place = Location(holder.key.path, min(line, said.name_line), said.name_line)
            sources = (symbol, definition.symbol)
            return _Found(place, owner, verb, handler, group, sources)

        # An attribute with a template is a route of its own; those with only a method belong to
        # the routes of [Route], or to that of the controller.
        only = [one for one in selectors if one.methods and one.template is None]
        whole = [one for one in selectors if one.methods and one.template is not None]
        routes = [one for one in selectors if not one.methods and one.template is not None]
        pairs: list[tuple[str, Said | None, int]] = [
            (verb, one.template, one.line) for one in whole for verb in one.methods
        ]
        for route in routes:
            if only:
                pairs += [(v, route.template, one.line) for one in only for v in one.methods]
            elif not whole:
                pairs.append(("ANY", route.template, route.line))
        if not routes:
            pairs += [(verb, None, one.line) for one in only for verb in one.methods]
        if not pairs:
            if bases:
                pairs.append(("ANY", None, said.name_line))
            else:
                made = found("ANY", said.name_line)
                made.paths, made.open = {"/": None}, CONVENTIONAL
                yield made
                return
        prefix = self._mounted
        for verb, template, line in pairs:
            if template is None and not bases:
                made = found(verb, line)
                made.paths, made.open = {"/": None}, CONVENTIONAL
                yield made
                continue
            starts = bases or [Said(("",))]
            if template is not None and all(v.startswith(("/", "~/")) for v in template.values):
                starts = [Said(("",))]
            for start in starts:
                made = found(verb, line)
                ends = template or Said(("",))
                made.paths = {
                    joined(before, _filled(a, tokens), _filled(b.removeprefix("~"), tokens)): None
                    for before, a, b in product(prefix.values, start.values, ends.values)
                }
                made.open = start.open or ends.open or prefix.open
                yield made

    @cached_property
    def _mounted(self) -> Said:
        """The address in front of all controllers, when `MapControllers` is called on a group."""
        for path, site, at in self._linker.sites():
            call = site.expr
            if not isinstance(call, Call) or call.name != "MapControllers":
                continue
            if self._linker.in_tests(path) or not isinstance(call.function, Member):
                continue
            for frame in self._routes.frames(path, site.scope):
                said = self._routes.prefix(call.function.of, at, frame)
                if said.open is None and any(value.strip("/") for value in said.values):
                    return said
        return Said(("",))


def _filled(template: str, tokens: dict[str, str]) -> str:
    """`[controller]` and the like put in; `[[x]]` stands for `[x]`."""
    out = template.replace("[[", "\0").replace("]]", "\1")
    for name, value in tokens.items():
        out = out.replace(f"[{name}]", value)
    return out.replace("\0", "[").replace("\1", "]")
