"""What an expression stands for, as far as the code of a project says it (S30).

`Evaluator` follows names through functions, imports and classes, the way the program would, and
stops where only running it would tell. A setting has the value the code gives it when nobody sets
it: `prefix: str = "/api"` and `os.getenv("PREFIX", "/api")` are both "/api".

A function runs once for every call of it (`Frame`): `router(prefix="/a")` and `router(prefix="/b")`
make two routers out of the same lines. What is made has its place and its call as identity
(`Thing`), so a router is the same one wherever the code names it.

The value `None` of this module means that it is not known; the `None` of the code is `UNSET`.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace

from coderag.adapters.python.expressions import (
    Assigned,
    Call,
    Defined,
    Either,
    Expr,
    FileValues,
    If,
    Item,
    Items,
    Join,
    Loop,
    Member,
    Name,
    Nothing,
    Pairs,
    Parameter,
    Pattern,
    Scope,
    ScopeKind,
    Site,
    Text,
    Within,
)
from coderag.adapters.python.modules import ModuleMap
from coderag.adapters.records import Import
from coderag.chunking.builtin_names import BUILTIN_NAMES

_DEEPEST = 60
_MOST_STEPS = 5_000  # of one question
_MOST_CONTEXTS = 64  # calls and rounds of loops the code of one place is looked at in
_LONGEST_TEXT = 2_000
# What gives back the text or the list it is given, and what can be done with a text.
_SAME = frozenset({"str", "list", "tuple", "set", "sorted", "reversed"})
_TEXT_METHODS = frozenset({"strip", "lstrip", "rstrip", "lower", "removeprefix", "removesuffix"})
_AT_THE_END = frozenset({"rstrip", "removesuffix"})
_GETTERS = frozenset({"getenv", "get"})  # os.getenv(name, default), os.environ.get(name, default)

Place = tuple[str, int]  # (path, scope)


# --- values ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tail:
    """A text of which only the end is known."""

    text: str = ""


@dataclass(frozen=True, slots=True)
class Unset:
    pass


@dataclass(frozen=True, slots=True)
class Module:
    name: str  # from the root of the repository


@dataclass(frozen=True, slots=True)
class External:
    """Something of another library or of Python itself."""

    name: str


@dataclass(frozen=True, slots=True)
class Fn:
    path: str
    scope: int
    frame: int | None = None  # the call it was defined in
    this: "Value" = None  # the object it is taken from


@dataclass(frozen=True, slots=True)
class Cls:
    path: str
    scope: int


@dataclass(frozen=True, slots=True)
class Thing:
    """What a class makes. The place and the call it was made in tell it from another one."""

    of: Cls | External
    path: str
    line: int
    column: int
    frame: int | None = None
    loop: "Names" = ()
    named: "Names" = ()  # what it was given by name


@dataclass(frozen=True, slots=True)
class Table:
    pairs: tuple[tuple["Value", "Value"], ...]


# A list is a tuple of values.
Value = str | Tail | Unset | Module | External | Fn | Cls | Thing | Table | tuple | None
Names = tuple[tuple[str, Value], ...]
UNSET = Unset()


@dataclass(frozen=True, slots=True)
class _Missing:
    """There is nothing of that name here."""


_MISSING = _Missing()


@dataclass(frozen=True, slots=True)
class Frame:
    """A call of a function."""

    place: Place
    given: Names
    outer: int | None  # the call the function was defined in


@dataclass(frozen=True, slots=True)
class Context:
    """Where an expression is evaluated."""

    path: str
    scope: int = 0
    frame: int | None = None
    loop: Names = ()  # what the names of the loops around it are in this round


# --- the evaluator --------------------------------------------------------------------------------


class Evaluator:
    def __init__(
        self, files: Mapping[str, FileValues], modules: ModuleMap, imports: Iterable[Import]
    ) -> None:
        self._files = files
        self._modules = modules
        self._imports: dict[tuple[str, str, str | None], list[Import]] = defaultdict(list)
        for row in imports:
            self._imports[row.path, row.name, row.scope].append(row)
        self._frames: list[Frame] = []
        self._frame_ids: dict[Frame, int] = {}
        self._known: dict[tuple, Value] = {}  # what a name is set to, by place, call and round
        self._calls_in: dict[Place, tuple[int | None, ...]] = {}
        self._looking: set[Place] = set()
        self._callers: dict[Place, list[tuple[str, Site]]] | None = None
        self._depth = 0
        self._steps = 0

    # --- expressions -----------------------------------------------------------------------------

    @contextmanager
    def _deeper(self):
        if self._depth == 0:
            self._steps = 0
        self._depth += 1
        self._steps += 1
        try:
            yield self._depth <= _DEEPEST and self._steps <= _MOST_STEPS
        finally:
            self._depth -= 1

    def value(self, expr: Expr | None, context: Context) -> Value:
        with self._deeper() as goes_on:
            return self._value(expr, context) if goes_on else None

    def _value(self, expr: Expr | None, context: Context) -> Value:  # noqa: PLR0911
        match expr:
            case Text(value=text):
                return text[:_LONGEST_TEXT]
            case Nothing():
                return UNSET
            case Name(name=name, line=line):
                return self.name(name, line, context)
            case Member(of=of, name=name):
                return self.member(self.value(of, context), name)
            case Item(of=of, index=index):
                return _item(self.value(of, context), self.value(index, context))
            case Join(parts=parts):
                return _joined([self.value(part, context) for part in parts])
            case Either(options=options):
                return self._either(options, context)
            case If(test=test, then=then, other=other):
                holds = _holds(self.value(test, context))
                if holds is not None:
                    return self.value(then if holds else other, context)
                return _agreed([self.value(then, context), self.value(other, context)])
            case Call():
                return self._called(expr, context)
            case Items(items=items):
                return tuple(self.value(item, context) for item in items)
            case Pairs(pairs=pairs):
                return Table(
                    tuple((self.value(k, context), self.value(v, context)) for k, v in pairs)
                )
            case Defined(scope=scope):
                if self._scope(context.path, scope).kind is ScopeKind.CLASS:
                    return Cls(context.path, scope)
                return Fn(context.path, scope, context.frame)
            case Within(scope=scope, of=of):
                frame = self._frame_of_method(context.path, scope)
                return self.value(of, Context(context.path, scope, frame))
        return None

    def _either(self, options: Sequence[Expr], context: Context) -> Value:
        value: Value = None
        for option in options:
            value = self.value(option, context)
            if _holds(value) is not False:
                return value
        return value

    # --- names -----------------------------------------------------------------------------------

    def _scope(self, path: str, scope: int) -> Scope:
        return self._files[path].scopes[scope]

    def name(self, name: str, line: int | None, context: Context) -> Value:
        """What a name stands for where it is read; `line` is None when it is read from elsewhere,
        and has the last value it is given."""
        for known, value in context.loop:
            if known == name:
                return value
        found = self._named(name, line, context)
        if isinstance(found, _Missing):
            return External(name) if name in BUILTIN_NAMES else None
        return found

    def _named(self, name: str, line: int | None, context: Context) -> Value | _Missing:
        """A name of the scopes around a place, from the inside out."""
        path, frame = context.path, context.frame
        index: int | None = context.scope
        first = True
        while index is not None:
            scope = self._scope(path, index)
            if scope.outer is None:
                frame = None
            if first or scope.kind is not ScopeKind.CLASS:  # a method does not see its class
                here = replace(context, scope=index, frame=frame)
                row = self._bound(path, name, scope.symbol, line if first else None)
                found = self._assigned(scope.assigned, name, line if first else None, here)
                if isinstance(found, _Missing) or (found == UNSET and row is not None):
                    found = found if row is None else self._from(row)
                if not isinstance(found, _Missing):
                    return found
            if scope.kind is ScopeKind.FUNCTION:
                running = self._frames[frame] if frame is not None else None
                if running is not None and running.place == (path, index):
                    given, frame = dict(running.given), running.outer
                else:
                    given = dict(self._frames[self.frame(Fn(path, index))].given)
                if name in given:
                    return given[name]
            index, first = scope.outer, False
        return _MISSING

    def _assigned(
        self, entries: Sequence[Assigned], name: str, line: int | None, context: Context
    ) -> Value | _Missing:
        """The value of a name in a scope: of the last statement that sets it for sure, and of those
        after it that may set it again."""
        seen = [
            index
            for index, entry in enumerate(entries)
            if entry.name == name and (line is None or entry.line < line)
        ]
        if not seen:
            return _MISSING
        for position in range(len(seen) - 1, -1, -1):
            if entries[seen[position]].sure:
                seen = seen[position:]
                break
        loop = context.loop if any(entries[index].in_loop for index in seen) else ()
        here = replace(context, loop=loop)
        key = (here, id(entries), tuple(seen))
        if key not in self._known:
            self._known[key] = None  # a name that is set to itself is not known
            self._known[key] = _agreed([self.value(entries[i].value, here) for i in seen])
        return self._known[key]

    # --- imports and modules ---------------------------------------------------------------------

    def _bound(self, path: str, name: str, symbol: str | None, line: int | None) -> Import | None:
        """The import that gives a name its meaning in a scope."""
        rows = self._imports.get((path, name, symbol), ())
        before = [row for row in rows if line is None or row.line < line]
        return (before or rows)[-1] if rows else None

    def _from(self, row: Import) -> Value:
        if row.module is None:
            return None
        if row.imported is None:
            # `import a.b.c` binds `a`; `import a.b.c as x` binds x to a.b.c.
            parts, written = row.module.split("."), row.written.split(".")
            if row.name == written[0]:
                parts = parts[: len(parts) - len(written) + 1]
            return self._module(".".join(parts))
        if self._modules.path_of(row.module) == row.path:  # `from . import users` in a package
            return self._module(f"{row.module}.{row.imported}")
        return self._of_module(row.module, row.imported)

    def _module(self, name: str) -> Module | External:
        return Module(name) if self._modules.holds(name) else External(name)

    def _of_module(self, module: str, name: str) -> Value:
        """`name` in a module: what it defines or imports, else a module below it."""
        path = self._modules.path_of(module)
        if path is not None and path in self._files:
            with self._deeper() as goes_on:  # two files can import a name from each other
                found = self._named(name, None, Context(path)) if goes_on else None
            if not isinstance(found, _Missing):
                return found
        below = f"{module}.{name}"
        if self._modules.holds(below):
            return Module(below)
        return None if path is not None else External(below)  # a folder has nothing of its own

    # --- members ---------------------------------------------------------------------------------

    def member(self, of: Value, name: str) -> Value:
        """`of.name`."""
        found: Value | _Missing = _MISSING
        match of:
            case Module(name=module):
                return self._of_module(module, name)
            case External(name=outside):
                return External(f"{outside}.{name}")
            case Cls():
                found = self._in_class(of, name, of)
            case Thing(of=made_by, named=named):
                if name in dict(named):
                    return dict(named)[name]
                if isinstance(made_by, Cls):
                    found = self._in_class(made_by, name, of)
            case str() if name == "value":  # of an Enum: `Prefix.USERS.value`
                return of
        return None if isinstance(found, _Missing) else found

    def _in_class(self, cls: Cls, name: str, this: Value, depth: int = 0) -> Value | _Missing:
        """An attribute of a class: what its methods set, what its body sets, else of its bases."""
        scope = self._scope(cls.path, cls.scope)
        here = Context(cls.path, cls.scope)
        for entries in (scope.attributes, scope.assigned):
            found = self._assigned(entries, name, None, here)
            if isinstance(found, Fn):
                bound = replace(found, this=this)
                is_property = self._scope(bound.path, bound.scope).is_property
                return self.returned(bound) if is_property else bound
            if not isinstance(found, _Missing):
                return found
        for base in self.bases(cls) if depth < _DEEPEST else ():
            if isinstance(base, Cls):
                found = self._in_class(base, name, this, depth + 1)
                if not isinstance(found, _Missing):
                    return found
        return _MISSING

    def bases(self, cls: Cls) -> list[Value]:
        scope = self._scope(cls.path, cls.scope)
        around = Context(cls.path, scope.outer or 0)
        return [self.value(base, around) for base in scope.bases]

    def family(self, of: Value, depth: int = 0) -> Iterable[str]:
        """The names of the class that made something and of the classes it comes from."""
        if isinstance(of, Thing):
            of = of.of
        if isinstance(of, External):
            yield of.name
        elif isinstance(of, Cls) and depth < _DEEPEST:
            yield self._scope(of.path, of.scope).name
            for base in self.bases(of):
                if base != of:
                    yield from self.family(base, depth + 1)

    # --- calls -----------------------------------------------------------------------------------

    def _called(self, expr: Call, context: Context) -> Value:
        arguments = tuple(self.value(a, context) for a in expr.arguments)
        named = tuple((name, self.value(a, context)) for name, a in expr.named)
        if isinstance(expr.function, Member):
            of = self.value(expr.function.of, context)
            if isinstance(of, str | Tail):
                return _of_text(of, expr.function.name, arguments)
            if isinstance(of, Table):
                return _of_table(of, expr.function.name)
            function = self.member(of, expr.function.name)
        else:
            function = self.value(expr.function, context)
        if isinstance(function, Fn):
            return self.returned(function, arguments, named)
        place = context.path, expr.line, expr.column, context.frame, context.loop
        if isinstance(function, Cls):
            return Thing(function, *place, named)
        words = dict(named)
        if isinstance(words.get("default"), str):  # Field(default=...), config("X", default=...)
            return words["default"]
        if not isinstance(function, External):
            return None
        last = function.name.rpartition(".")[2]
        if isinstance(words.get("default_factory"), Cls):
            return Thing(words["default_factory"], *place)
        if last in _GETTERS and arguments:
            return arguments[1] if len(arguments) > 1 else UNSET
        if last in _SAME or last == "Field":
            return arguments[0] if arguments else None
        return Thing(function, *place, named)

    def returned(self, function: Fn, arguments: tuple = (), named: Names = ()) -> Value:
        """What a call of a function of the project gives back."""
        scope = self._scope(function.path, function.scope)
        frame = self.frame(function, arguments, named)
        here = Context(function.path, function.scope, frame)
        return _agreed([self.value(expr, here) for expr in scope.returns])

    def frame(self, function: Fn, arguments: tuple = (), named: Names = ()) -> int:
        """A call of a function. A parameter that is not given has its default, else it is some
        object of its type."""
        scope = self._scope(function.path, function.scope)
        given: dict[str, Value] = {}
        by_place = [p.name for p in scope.parameters if not p.by_name]
        if scope.this is not None and scope.outer is not None:
            cls = Cls(function.path, scope.outer)
            given[by_place.pop(0)] = function.this or Thing(cls, cls.path, 0, cls.scope)
        given |= dict(zip(by_place, arguments, strict=False))
        parameters = {p.name: p for p in scope.parameters}
        given |= {name: value for name, value in named if name in parameters}
        around = Context(function.path, scope.outer or 0, function.frame)
        for name, parameter in parameters.items():
            if name not in given:
                given[name] = self._default(parameter, function, around)
        record = Frame((function.path, function.scope), tuple(given.items()), function.frame)
        if record not in self._frame_ids:
            self._frame_ids[record] = len(self._frames)
            self._frames.append(record)
        return self._frame_ids[record]

    def _default(self, parameter: Parameter, function: Fn, around: Context) -> Value:
        if parameter.default is not None:
            return self.value(parameter.default, around)
        if parameter.annotation is None:
            return None
        head, *rest = parameter.annotation.split(".")
        found = self.name(head, None, around)
        for name in rest:
            found = self.member(found, name)
        if isinstance(found, Cls | External):
            return Thing(found, function.path, 0, function.scope)
        return None

    # --- where code runs -------------------------------------------------------------------------

    def contexts(self, path: str, scope: int, loops: Sequence[Loop] = ()) -> list[Context]:
        """Every call and every round of a loop the code of a place runs in."""
        found = [Context(path, scope, frame) for frame in self._frames_of(path, scope)]
        return self._rounds(loops, found)

    def _rounds(self, loops: Sequence[Loop], contexts: list[Context]) -> list[Context]:
        for loop in loops:
            rounds = []
            for context in contexts:
                of = self.value(loop.of, context)
                items = tuple(key for key, _ in of.pairs) if isinstance(of, Table) else of
                # What is in a list that is empty where it is made is not known: it is filled later.
                for item in items if isinstance(items, tuple) and items else (None,):
                    names = (*_unpacked(loop.names, item), *context.loop)
                    rounds.append(replace(context, loop=names))
            contexts = rounds[:_MOST_CONTEXTS]
        return contexts

    def _frames_of(self, path: str, index: int) -> tuple[int | None, ...]:
        """The calls the code of a scope runs in."""
        place = path, index
        if place in self._calls_in:
            return self._calls_in[place]
        scope = self._scope(path, index)
        if scope.outer is None:
            return (None,)
        if scope.this is not None:
            return (self._frame_of_method(path, index),)
        outer = self._frames_of(path, scope.outer)
        if scope.kind is ScopeKind.CLASS:
            return outer
        unknown = {self.frame(Fn(path, index, frame)): None for frame in outer}
        if not scope.parameters:
            found = unknown
        elif place in self._looking:  # it calls itself
            return tuple(unknown)
        else:
            self._looking.add(place)
            found = dict.fromkeys(self._called_with(place)) or unknown
            self._looking.discard(place)
        self._calls_in[place] = tuple(found)[:_MOST_CONTEXTS]
        return self._calls_in[place]

    def _called_with(self, place: Place) -> Iterable[int]:
        for path, site in self._callers_of(place):
            for context in self.contexts(path, site.scope, site.loops):
                function = self.value(site.call.function, context)
                if isinstance(function, Fn) and (function.path, function.scope) == place:
                    yield self.frame(function, *self._given(site.call, context))

    def _given(self, call: Call, context: Context) -> tuple[tuple, Names]:
        arguments = tuple(self.value(argument, context) for argument in call.arguments)
        return arguments, tuple((name, self.value(a, context)) for name, a in call.named)

    def _callers_of(self, place: Place) -> list[tuple[str, Site]]:
        """The calls of a function or a class that hand something over."""
        if self._callers is None:
            self._callers = defaultdict(list)
            asked, self._depth = (self._depth, self._steps), 0
            for path, values in self._files.items():
                for site in values.sites:
                    if site.decorates is None and (site.call.arguments or site.call.named):
                        here = self._rounds(site.loops, [Context(path, site.scope)])
                        called = [self.value(site.call.function, context) for context in here]
                        for of in dict.fromkeys(called):
                            if isinstance(of, Fn | Cls):
                                self._callers[of.path, of.scope].append((path, site))
            self._depth, self._steps = asked
            self._known.clear()  # what was found while not all calls were known
            self._calls_in.clear()
        return self._callers.get(place, [])

    def _frame_of_method(self, path: str, index: int) -> int:
        """Methods are looked at once, for one object of their class: what `__init__` is given is
        known when the class is used in one place."""
        scope = self._scope(path, index)
        assert scope.outer is not None
        given: tuple[tuple, Names] = ((), ())
        if scope.name == "__init__" and (path, index) not in self._looking:
            self._looking.add((path, index))
            made = [
                self._given(site.call, context)
                for at, site in self._callers_of((path, scope.outer))
                for context in self.contexts(at, site.scope, site.loops)
            ]
            self._looking.discard((path, index))
            if len(set(made)) == 1:
                given = made[0]
        return self.frame(Fn(path, index), *given)


# --- what is known of a value ---------------------------------------------------------------------


def _holds(value: Value) -> bool | None:
    """Whether a value counts as true; None when that is not known."""
    if value is None or isinstance(value, Tail):
        return None
    return bool(value) if isinstance(value, str | tuple) else not isinstance(value, Unset)


def _agreed(values: Sequence[Value]) -> Value:
    """The value that all ways lead to. A way that gives nothing does not count beside others."""
    values = [value for value in values if value != UNSET] or [UNSET]
    return values[0] if all(value == values[0] for value in values) else None


def _joined(values: Sequence[Value]) -> Value:
    if any(isinstance(value, tuple) for value in values):  # a sum of lists
        return tuple(item for value in values if isinstance(value, tuple) for item in value)
    text, whole = "", True
    for value in values:
        if isinstance(value, str):
            text += value
        else:
            text, whole = value.text if isinstance(value, Tail) else "", False
    return text[:_LONGEST_TEXT] if whole else Tail(text[:_LONGEST_TEXT])


def _item(of: Value, index: Value) -> Value:
    if isinstance(of, Table):
        return next((value for key, value in of.pairs if key == index), None)
    if isinstance(of, tuple) and isinstance(index, str) and index.isdigit():
        return of[int(index)] if int(index) < len(of) else None
    return None


def _of_text(of: str | Tail, name: str, arguments: tuple) -> Value:
    """A method of a text."""
    if name not in _TEXT_METHODS or not all(isinstance(argument, str) for argument in arguments):
        return Tail()
    if isinstance(of, Tail) and name not in _AT_THE_END:
        return Tail()
    try:
        changed = getattr(of.text if isinstance(of, Tail) else of, name)(*arguments)
    except TypeError:
        return Tail()
    return Tail(changed) if isinstance(of, Tail) else changed


def _of_table(of: Table, name: str) -> Value:
    match name:
        case "items":
            return of.pairs
        case "values":
            return tuple(value for _, value in of.pairs)
        case "keys":
            return tuple(key for key, _ in of.pairs)
    return None


def _unpacked(names: Pattern, value: Value) -> Names:
    """What the names of a loop are in one round."""
    if isinstance(names, str):
        return ((names, value),) if names else ()
    parts = value if isinstance(value, tuple) and len(value) == len(names) else (None,) * len(names)
    return tuple(
        pair for name, part in zip(names, parts, strict=True) for pair in _unpacked(name, part)
    )
