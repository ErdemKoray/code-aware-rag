"""What an expression stands for, as far as the code of a project says it (S28).

`Evaluator` follows names through functions, imports, objects and classes, the way the program
would, and stops where only running it would tell: an environment variable, an answer, an argument
nobody gave. What it does not know becomes a `Var` with the name it has in the code, so
`${API}/users/${id}` is known to be `<API>/users/<id>`.

A condition it cannot decide is not guessed: `each_way` runs an evaluation once for every way the
conditions can turn out. The same condition turns out the same way within one run, so
`url = id ? A : B; method = id ? "PUT" : "POST"` has two outcomes, not four. The first outcome is
the one that is written first, except where the code asks whether it runs in a browser
(`typeof window`): there it does.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TypeVar

from coderag.adapters.records import MODULE, symbol_id
from coderag.adapters.typescript.expressions import (
    Array,
    Call,
    Class,
    ClassNote,
    Either,
    Expr,
    First,
    Flag,
    From,
    Function,
    If,
    Item,
    Join,
    Member,
    Name,
    New,
    Not,
    Nothing,
    Object,
    Other,
    Param,
    Same,
    ScriptNotes,
    Text,
    Within,
    dotted,
)
from coderag.adapters.typescript.modules import Modules

MAX_WAYS = 12  # outcomes of one evaluation that are looked at
_MAX_DEPTH = 80
_MAX_STEPS = 4_000

T = TypeVar("T")
Place = tuple[str, int]  # a function: (path, its scope)


# --- values ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OfType:
    """What a type says of something unknown: it is a `Repository`, or the `save` of one."""

    path: str  # of the file the type is written in
    type: str
    member: str | None = None


@dataclass(frozen=True, slots=True)
class Shared:
    """A context of React, by the name it is made under at the top of a file. What a component
    reads out of it is not followed here: who provides it, the linker knows."""

    path: str = ""  # both empty until the name is known
    name: str = ""
    provides: bool = False  # its `Provider`, and not the context itself
    read: tuple[str, ...] | None = None  # by `useContext`: all of it (), or `login` of it

    def member(self, name: str) -> "Shared | None":
        if self.read is not None:
            return replace(self, read=(*self.read, name))
        return replace(self, provides=True) if name == "Provider" and not self.provides else None


@dataclass(frozen=True, slots=True)
class Var:
    """Something unknown. `why` is one of the words of `Ref.resolution`, or "environment"."""

    name: str
    why: str = "variable"
    given_to: Place | None = None  # the function that gets it as a parameter
    package: str | None = None  # where it comes from, when that is another package
    of_type: OfType | None = None
    shared: Shared | None = None  # a context of React, or what is read out of one


@dataclass(frozen=True, slots=True)
class Edge:
    """In a text: up to here it came from a name, `${BASE}`, and was not written in place."""


@dataclass(frozen=True, slots=True)
class Str:
    parts: tuple["str | Var | Edge", ...]

    @property
    def literal(self) -> str | None:
        """The text, when all of it is known."""
        known = [part for part in self.parts if not isinstance(part, Edge)]
        if all(isinstance(part, str) for part in known):
            return "".join(str(part) for part in known)
        return None

    @property
    def says_something(self) -> bool:
        return any(isinstance(part, str) and part for part in self.parts)


@dataclass(frozen=True, slots=True)
class Null:
    pass


@dataclass(frozen=True, slots=True)
class Bool:
    value: bool


@dataclass(frozen=True, slots=True)
class Frame:
    """A function that is being run: what it was given, and the function it was made in."""

    place: Place
    arguments: tuple["Value", ...]
    this: "Value | None" = None
    outer: "Frame | None" = None


@dataclass(frozen=True, slots=True)
class Context:
    path: str
    scope: int = 0
    frame: Frame | None = None


@dataclass(frozen=True, slots=True)
class Obj:
    entries: tuple[tuple[str | None, Expr], ...]
    context: Context


@dataclass(frozen=True, slots=True)
class Arr:
    items: tuple[Expr, ...]
    context: Context


@dataclass(frozen=True, slots=True)
class Fn:
    path: str
    scope: int
    frame: Frame | None = None
    this: "Value | None" = None


@dataclass(frozen=True, slots=True)
class Module:
    path: str


@dataclass(frozen=True, slots=True)
class Cls:
    path: str
    index: int
    frame: Frame | None = None


@dataclass(frozen=True, slots=True)
class Instance:
    of: Cls
    arguments: tuple["Value", ...] | None = None  # None: made elsewhere
    by_type: bool = False  # only its type is known: it can be one of a class below that


@dataclass(frozen=True, slots=True)
class External:
    """Something of another package, by its full name: `axios`, `react.useState`."""

    package: str
    name: str  # "" for the package itself or its default export

    @property
    def full(self) -> str:
        return f"{self.package}.{self.name}" if self.name else self.package


@dataclass(frozen=True, slots=True)
class Global:
    name: str


@dataclass(frozen=True, slots=True)
class Client:
    """axios or an instance of it, or a client of `openapi-fetch`."""

    base: "Value | None" = None
    package: str = "axios"


@dataclass(frozen=True, slots=True)
class Verb:
    """A method of a client: `api.get`; without a name when that is computed."""

    of: Client
    name: str


Value = (
    Var
    | Str
    | Null
    | Bool
    | Obj
    | Arr
    | Fn
    | Module
    | Cls
    | Instance
    | External
    | Global
    | Client
    | Verb
)
NULL = Null()
# The name of a parameter that is an address itself, not a part of one.
SAYS_PATH = re.compile(r"(?i)(?:path|pathname|url|uri|endpoint|route|resource|href)$")

SPREAD = "..."  # before the name of what an object may have from one that is spread into it

VERBS = frozenset({"get", "delete", "head", "options", "post", "put", "patch"})
_CLIENT_METHODS = VERBS | {"request", "postForm", "putForm", "patchForm", "create", "getUri"}
OPENAPI = "openapi-fetch"  # client.GET("/users/{id}", { params }), by the description of an API
_METHODS = {
    "axios": _CLIENT_METHODS,
    OPENAPI: frozenset({verb.upper() for verb in VERBS} | {"TRACE", "request"}),
}
_WINDOW = frozenset({"window", "globalThis", "self", "global"})
_ONLY_IN_A_BROWSER = frozenset({"typeof window", "typeof document", "typeof navigator"})
_SAME_TEXT = frozenset(  # methods of a text whose result is as good as the text
    "toString valueOf trim trimEnd trimStart replace replaceAll normalize slice substring".split()
)
_HTTP_PATTERN = re.compile(r"/\^\(?(?:\?:)?http")
_AS_TEXT = frozenset({"encodeURIComponent", "encodeURI", "decodeURIComponent", "String"})
_GIVES_FIRST = frozenset(  # what these make of a function or an object is that function or object
    # `await (await client()).get()`: the grammar takes this `await` for the name of a function
    "useCallback memo forwardRef observer cache useRef useState Object.freeze withRouter "
    "await".split()
)
_GIVES_RESULT = frozenset({"useMemo", "lazy", "dynamic"})  # and what these make, what it returns
_REACT = frozenset({"react", "preact", "preact/compat", "preact/hooks"})
_READS_CONTEXT = frozenset({"useContext", "use"})
GLOBALS = frozenset(
    "fetch console window document globalThis self global process navigator location history "
    "localStorage sessionStorage setTimeout clearTimeout setInterval clearInterval queueMicrotask "
    "requestAnimationFrame cancelAnimationFrame alert confirm prompt parseInt parseFloat isNaN "
    "isFinite encodeURIComponent encodeURI decodeURIComponent decodeURI structuredClone atob btoa "
    "require module exports Object Array String Number Boolean BigInt Symbol Math JSON Date RegExp "
    "Error TypeError RangeError SyntaxError AggregateError Promise Map Set WeakMap WeakSet WeakRef "
    "Proxy Reflect Intl URL URLSearchParams FormData Blob File FileReader Headers Request Response "
    "AbortController AbortSignal Event CustomEvent EventSource WebSocket XMLHttpRequest Worker "
    "Image Audio Notification MutationObserver ResizeObserver IntersectionObserver TextEncoder "
    "TextDecoder crypto performance Buffer getComputedStyle matchMedia Uint8Array Float32Array "
    "Float64Array Int32Array ArrayBuffer DataView DOMParser setImmediate".split()
)


def _begins_part(made: Sequence[str | Var | Edge]) -> bool:
    """Whether a part of a path is still to come: nobody means `/users/${id}` without the id."""
    return bool(made) and isinstance(made[-1], str) and made[-1].endswith("/")


def _by_name(made: Value, path: str, name: str) -> Value:
    """A context of React is known by the name it gets where it is made."""
    if isinstance(made, Var) and made.shared == Shared():
        return replace(made, shared=Shared(path, name))
    return made


def _is_state(expr: Expr) -> bool:
    """`useState(...)`, `React.useState(...)`"""
    if not isinstance(expr, Call):
        return False
    function = expr.function
    return isinstance(function, Name | Member) and function.name == "useState"


def _says_where(value: Value) -> bool:
    """Whether a text is an address, or a path: `https://...`, `/api`, `localhost:8000`."""
    first = value.parts[0] if isinstance(value, Str) and value.parts else None
    return isinstance(first, str) and re.search(r"[/:.]", first) is not None


def _stands_in(other: Value, unknown: Value) -> bool:
    """Whether `other` can be taken for what is not known, in `unknown ?? other`. An address can,
    and so can the default of a setting. But `id ?? ""` is an id: the text says nothing of it."""
    if not isinstance(other, Str) or _says_where(other):
        return True
    first = unknown.parts[0] if isinstance(unknown, Str) and unknown.parts else unknown
    if isinstance(first, Var) and first.why == "environment":
        return True
    # `options.method ?? "GET"`: the object need not have one. A method that is handed on is there.
    may_be_missing = isinstance(first, Global) or (isinstance(first, Var) and not first.given_to)
    return (
        may_be_missing
        and isinstance(first, Var | Global)
        and "." in first.name
        and (other.literal or "").lower() in VERBS
    )


class Evaluator:
    def __init__(self, notes: Mapping[str, ScriptNotes], modules: Modules) -> None:
        self.notes = notes
        self.modules = modules
        self.seen: set[str] = set()  # ids of the symbols the last evaluation went through
        self._known: dict[tuple[str, str], tuple[Value, frozenset[str]]] = {}
        self._axios_base: tuple[Value | None] | None = None
        self._depth = self._steps = 0
        self._given: Mapping[object, bool] = {}
        self._asked: dict[object, bool] = {}  # open conditions -> how they turn out first
        self._decided = 0  # how often an open condition was looked at
        self._in_browser = False  # while a condition is asked how it turns out there

    # --- running ---------------------------------------------------------------------------------

    def each_way(self, run: Callable[[], T]) -> list[T]:
        """The results of an evaluation, one for each way its open conditions can turn out."""
        state = (self._given, self._asked, self._depth, self._steps, self.seen)
        waiting: list[dict[object, bool]] = [{}]
        results = []
        while waiting and len(results) < MAX_WAYS:
            given = waiting.pop(0)
            self._given, self._asked, self._depth, self._steps = given, {}, 0, 0
            self.seen = set()
            results.append(run())
            before: dict[object, bool] = {}
            for test, first in self._asked.items():
                waiting.append({**given, **before, test: not first})
                before[test] = first
        self._given, self._asked, self._depth, self._steps, self.seen = state
        return results

    def _decide(self, test: Expr, context: Context) -> bool:
        if self._in_browser:
            return True
        self._decided += 1
        key = (context.path, context.scope, test)
        if key in self._given:
            return self._given[key]
        if key not in self._asked:
            self._asked[key] = self._first(test, context)
        return self._asked[key]

    def _first(self, test: Expr, context: Context) -> bool:
        """How a condition turns out in a browser; true when that says nothing."""
        self._in_browser = True
        try:
            return self.truth(test, context) is not False
        finally:
            self._in_browser = False

    @contextmanager
    def _deeper(self):
        self._depth += 1
        self._steps += 1
        try:
            yield self._depth < _MAX_DEPTH and self._steps < _MAX_STEPS
        finally:
            self._depth -= 1

    # --- names -----------------------------------------------------------------------------------

    def holds(self, name: str, context: Context) -> int | None:
        """The scope that gives a name its value; None for a name of the language or the browser."""
        scopes = self.notes[context.path].scopes
        scope: int | None = context.scope
        while scope is not None:
            if name in scopes[scope].values:
                return scope
            scope = scopes[scope].parent
        return None

    def name(self, name: str, context: Context) -> Value:
        if name == "this":
            return self._this(context)
        if name == "super":
            return Var(name, "super")
        scope = self.holds(name, context)
        if scope is None:
            return Global(name)
        if scope == 0:
            return self._of_module(name, context.path)
        value = self.notes[context.path].scopes[scope].values[name]
        return self.value(value, Context(context.path, scope, context.frame))

    def _of_module(self, name: str, path: str) -> Value:
        """A name at the top of a file: the same wherever it is used, so it is kept."""
        written = self.notes[path].scopes[0].values[name]
        if self._in_browser:  # what is kept was found without knowing that
            return _by_name(self.value(written, Context(path)), path, name)
        key = (path, name)
        if key not in self._known:
            decided, seen = self._decided, self.seen
            self.seen = set()
            depth, steps = self._depth, self._steps
            made = _by_name(self.value(written, Context(path)), path, name)
            whole = depth < _MAX_DEPTH // 2 and self._steps < _MAX_STEPS
            found = frozenset(self.seen)
            self.seen = seen | found
            if self._decided > decided or not whole or self._given:
                return made
            self._steps = steps
            self._known[key] = (made, found)
        made, found = self._known[key]
        self.seen |= found
        return made

    def _this(self, context: Context) -> Value:
        within = self.notes[context.path].scopes[context.scope].within
        if within is None:
            return Var("this", "self")
        frame = context.frame
        while frame is not None:
            if frame.this is not None:
                return frame.this
            frame = frame.outer
        return Instance(Cls(context.path, within))

    def exported(self, path: str, name: str, depth: int = 0) -> Value | None:
        """What a file exports under a name, through re-exports."""
        notes = self.notes.get(path)
        if notes is None or depth > 20:
            return None
        self.seen.add(symbol_id(path, MODULE))
        if name in notes.exports:
            value = notes.exports[name]
            if isinstance(value, Name) and name == "default":
                made = self.name(value.name, Context(path))
            else:
                made = _by_name(self.value(value, Context(path)), path, name)
            return made
        for module in notes.stars if name != "default" else ():
            target = self.modules.of(path, module).path
            found = self.exported(target, name, depth + 1) if target is not None else None
            if found is not None:
                return found
        if name != "default" and "default" in notes.exports:  # module.exports = { name }
            whole = self.value(notes.exports["default"], Context(path))
            if isinstance(whole, Obj):
                return self._entry(whole, name)
        return None

    def _from(self, value: From, context: Context) -> Value:
        leads = self.modules.of(context.path, value.module)
        if leads.package is not None:
            name = "" if value.name in (None, "default") else str(value.name)
            if leads.package == "axios" and name in ("", "axios"):
                return Client(self._base_of_axios())
            return External(leads.package, name)
        if leads.path is None or leads.path not in self.notes:
            return Var(value.name or value.module, "import")
        if value.name is None:
            return Module(leads.path)
        found = self.exported(leads.path, value.name)
        return found if found is not None else Var(value.name, "import")

    def _base_of_axios(self) -> Value | None:
        """What the project gives to `axios.defaults.baseURL`."""
        if self._axios_base is None:
            self._axios_base = (None,)  # it can be made with axios itself
            for path, notes in sorted(self.notes.items()):
                for holder, written in notes.defaults:
                    if isinstance(self.value(holder, Context(path)), Client):
                        self._axios_base = (self.value(written, Context(path)),)
        return self._axios_base[0]

    # --- expressions -----------------------------------------------------------------------------

    def value(self, expr: Expr, context: Context) -> Value:
        with self._deeper() as may:
            if not may:
                return Var("...", "other")
            return self._value(expr, context)

    def _value(self, expr: Expr, context: Context) -> Value:  # noqa: PLR0911, PLR0912
        match expr:
            case Text(text):
                return Str((text,)) if text else Str(())
            case Name(name):
                return self.name(name, context)
            case Param():
                return self._parameter(expr, context)
            case From():
                return self._from(expr, context)
            case Member(of, name):
                return self.member(self.value(of, context), name)
            case Join(parts):
                return self._joined(parts, context)
            case Call():
                return self._called(expr, context)
            case New(function, arguments):
                return self._made(self.value(function, context), arguments, context)
            case Either():
                return self._either(expr, context)
            case If(test, then, other):
                holds = self.truth(test, context)
                if holds is None:
                    holds = self._decide(test, context)
                return self.value(then if holds else other, context)
            case Object(entries):
                return Obj(entries, context)
            case Array(items):
                return Arr(items, context)
            case Function(scope):
                return Fn(context.path, scope, context.frame)
            case Class(index):
                return Cls(context.path, index, context.frame)
            case Within(scope, of):
                return self.value(of, Context(context.path, scope))
            case First(of, name):
                first = self.value(of, context)
                changes = isinstance(first, Str | Bool | Null) and not _says_where(first)
                return Var(name, "other") if changes else first
            case Item(of, Text("0"), state) if _is_state(of):
                return self._state(of, state, context)
            case Item(of, index):
                return self._item(self.value(of, context), self.value(index, context))
            case Flag(value):
                return Bool(value)
            case Nothing():
                return NULL
            case Not() | Same():
                holds = self.truth(expr, context)
                return Var("condition", "other") if holds is None else Bool(holds)
            case Other(text):
                if self._in_browser and text in _ONLY_IN_A_BROWSER:
                    return Str(("object",))
                return Var(text, "environment" if text.startswith("import.meta") else "other")

    def _parameter(self, expr: Param, context: Context) -> Value:
        place = (context.path, expr.scope)
        frame = context.frame
        while frame is not None:
            if frame.place == place:
                if expr.rest:
                    return Var(expr.name, "local")
                if expr.position >= len(frame.arguments):
                    return NULL
                given = frame.arguments[expr.position]
                # `go = (p) => request(p)`: what `request` calls a path is one, whatever `go` says
                if isinstance(given, Var) and given.given_to and SAYS_PATH.search(expr.name):
                    return replace(given, name=expr.name)
                return given
            frame = frame.outer
        return Var(expr.name or f"argument{expr.position + 1}", "local", place)

    def _joined(self, parts: Sequence[Expr], context: Context) -> Value:
        made: list[str | Var | Edge] = []
        for position, part in enumerate(parts):
            value = self.value(part, context)
            if isinstance(value, Str):
                made += value.parts
                if position == 0 and not isinstance(part, Text) and value.says_something:
                    made.append(Edge())
            elif isinstance(value, Var):
                made.append(value)
            elif not isinstance(value, Null | Bool) or _begins_part(made):
                made.append(Var(_shown(part), "other"))
        return _text(made)

    def _either(self, expr: Either, context: Context) -> Value:
        left = self.value(expr.left, context)
        holds = self._holds(left)
        if expr.operator == "&&":
            return left if holds is False else self.value(expr.right, context)
        if isinstance(left, Null) or (expr.operator == "||" and holds is False):
            return self.value(expr.right, context)
        if isinstance(left, Var) or (isinstance(left, Str) and not left.says_something):
            right = self.value(expr.right, context)
            if isinstance(left, Str) and not left.parts:
                return left  # "" ?? x
            if isinstance(left, Var) and left.given_to and isinstance(right, Str | Bool):
                # A parameter with a default: whoever calls the function can say something else.
                # One that another function hands on (`{ method }`) is there, only not known.
                if self._is_own(left.given_to, context) or _says_where(right):
                    return right if self._decide(expr, context) else left
            if not isinstance(right, Var | Null):
                return right if _stands_in(right, left) else left
        if isinstance(left, Global):  # `window.config.API || "/api"`: a text, so no function
            right = self.value(expr.right, context)
            return right if isinstance(right, Str) and _stands_in(right, left) else left
        return left

    def _is_own(self, place: Place, context: Context) -> bool:
        """Whether code stands in the function that has this parameter."""
        path, function = place
        scope: int | None = context.scope if path == context.path else None
        while scope is not None and scope != function:
            scope = self.notes[path].scopes[scope].parent
        return scope is not None

    def truth(self, test: Expr, context: Context) -> bool | None:
        match test:
            case Not(of):
                holds = self.truth(of, context)
                return None if holds is None else not holds
            case Same(left, right):
                one, other = self.value(left, context), self.value(right, context)
                if isinstance(one, Str) and isinstance(other, Str):
                    if one.literal is not None and other.literal is not None:
                        return one.literal == other.literal
                if isinstance(one, Null) and isinstance(other, Null):
                    return True
                if isinstance(one, Null) or isinstance(other, Null):
                    known = other if isinstance(one, Null) else one
                    return None if isinstance(known, Var) else False
                return None
            case Either(left, right, operator):
                one, other = self.truth(left, context), self.truth(right, context)
                if operator == "&&":
                    return False if False in (one, other) else (True if one and other else None)
                return True if True in (one, other) else (False if one is other is False else None)
        value = self.value(test, context)
        if self._in_browser:
            if isinstance(value, Global) and value.name in ("window", "document", "navigator"):
                return True
            if isinstance(value, Var) and value.name.endswith("env.SSR"):
                return False
        return self._holds(value)

    @staticmethod
    def _holds(value: Value) -> bool | None:
        match value:
            case Null():
                return False
            case Bool(holds):
                return holds
            case Var() | Global() | External():
                return None
            case Str():
                if value.says_something:
                    return True
                return None if value.parts else False
        return True

    # --- members ---------------------------------------------------------------------------------

    def _entry(self, value: Obj, name: str) -> Value:
        """A property of an object; of one that is spread into it, if it can be there."""
        open_: Var | None = None
        for key, written in reversed(value.entries):
            if key == name:
                return self.value(written, value.context)
            if key is None:
                spread = self.value(written, value.context)
                if isinstance(spread, Obj):
                    with self._deeper() as may:  # an object can lead back to itself
                        found = self._entry(spread, name) if may else Var(name, "other")
                    if not isinstance(found, Null):
                        return found
                elif isinstance(spread, Var) and open_ is None:
                    shared = spread.shared.member(name) if spread.shared else None
                    open_ = replace(spread, name=f"{SPREAD}{spread.name}.{name}", shared=shared)
        return open_ if open_ is not None else NULL

    def member(self, of: Value, name: str) -> Value:  # noqa: PLR0911
        match of:
            case Null() | Obj() if name == "current":  # useRef(null): something sets it later
                found = self._entry(of, name) if isinstance(of, Obj) else NULL
                return Var(name, "other") if isinstance(found, Null) else found
            case Obj():
                return self._entry(of, name)
            case Module(path):
                found = self.exported(path, name)
                return found if found is not None else Var(name, "import")
            case Client(_, package):
                if name in _METHODS[package]:
                    return Verb(of, name)
                return of if name in ("default", "axios") else Var(name, "instance")
            case Instance(cls):
                found = self._in_class(cls, name, of)
                if found is not None:
                    return found
                known = (self.class_note(cls).symbol or "").partition("::")[2]
                promised = OfType(cls.path, known, name) if of.by_type and known else None
                return Var(f"this.{name}", "self", of_type=promised)
            case Cls():
                found = self._in_class(of, name, of)
                return found if found is not None else Var(name, "self")
            case External(package, inner):
                return External(package, f"{inner}.{name}" if inner else name)
            case Global(whole):
                if whole in _WINDOW:
                    return Global(name)
                if whole == "process" and name == "env":
                    return Var(f"process.{name}", "environment")
                return Global(f"{whole}.{name}")
            case Var():
                package = of.package
                why = of.why if of.why in ("environment", "local", "import") else "instance"
                typed = of.of_type if of.of_type and of.of_type.member is None else None
                asked = replace(typed, member=name) if typed is not None else None
                shared = of.shared.member(name) if of.shared else None
                return Var(f"{of.name}.{name}", why, of.given_to, package, asked, shared)
            case Fn() if name in ("bind", "call", "apply"):
                return of
            case Null():
                return NULL  # options?.method
            case Str() if name in ("href", "pathname"):
                return of
        return Var(name, "instance")

    def _in_class(self, cls: Cls, name: str, this: Value, depth: int = 0) -> Value | None:
        note = self.class_note(cls)
        around = Context(cls.path, note.scope, cls.frame)
        value: Value | None = None
        written = note.members.get(name)
        if isinstance(written, Function):
            return Fn(cls.path, written.scope, cls.frame, this)
        if name in note.assigned and note.constructor is not None:  # it runs after the fields
            frame = cls.frame
            if isinstance(this, Instance) and this.arguments is not None:
                frame = Frame((cls.path, note.constructor), this.arguments, this, cls.frame)
            value = self.value(note.assigned[name], Context(cls.path, note.constructor, frame))
        elif written is not None:
            made = Frame((cls.path, -1 - cls.index), (), this, cls.frame)
            value = self.value(written, replace(around, frame=made))
            value = replace(value, this=this) if isinstance(value, Fn) else value
        if name in note.types and (value is None or isinstance(value, Var | Null)):
            unknown = value if isinstance(value, Var) else Var(f"this.{name}", "self")
            return self._typed(unknown, note.types[name], around)
        if value is not None:
            return value
        if note.base is not None and depth < 8:
            base = self.value(note.base, around)
            if isinstance(base, Cls):
                return self._in_class(base, name, this, depth + 1)
        return None

    def _typed(self, unknown: Var, written: str, context: Context) -> Value:
        """What the type of a value says of it: an instance, when that is a class of the project."""
        if unknown.of_type is not None:
            return unknown
        of = self.value(dotted(written), context)
        if isinstance(of, Cls):
            return Instance(of, by_type=True)
        if of == Global("fetch"):  # `typeof fetch`
            return of
        package = of.package if isinstance(of, External) else unknown.package
        return replace(unknown, package=package, of_type=OfType(context.path, written))

    def class_note(self, cls: Cls) -> ClassNote:
        return self.notes[cls.path].classes[cls.index]

    def _state(self, of: Expr, name: str | None, context: Context) -> Value:
        """What `const [x, setX] = useState(first)` holds: not `first` for long, when something can
        set it. Only an address of the server, or something that sends requests, is taken for it."""
        first = self.value(of, context)
        if isinstance(first, Fn):  # useState(() => new Api())
            first = self.result(first, (), context)
        if name is None or _says_where(first):
            return first
        changes = isinstance(first, Str | Bool | Null | Obj | Arr)
        return Var(name, "other") if changes else first

    def _item(self, of: Value, index: Value) -> Value:
        key = index.literal if isinstance(index, Str) else None
        if key is not None:
            if isinstance(of, Arr):
                if key.isdigit() and int(key) < len(of.items):
                    return self.value(of.items[int(key)], of.context)
                return NULL
            if not key.isdigit():
                return self.member(of, key)
        if isinstance(of, Client):  # api[method]("/users")
            return Verb(of, "")
        if isinstance(of, Var):  # `const [state, dispatch] = useContext(Store)`
            shared = of.shared.member(key) if of.shared and key else None
            return replace(of, name=f"{of.name}[]", shared=shared)
        return Var("item", "other")

    def part(self, of: Value, name: str) -> Value:
        """`login` of an object, `1` of a list."""
        return self._item(of, Str((name,)))

    # --- calls -----------------------------------------------------------------------------------

    def _called(self, expr: Call, context: Context) -> Value:
        function = expr.function
        if isinstance(function, Member) and isinstance(function.of, Other) and expr.arguments:
            if function.name == "test" and _HTTP_PATTERN.match(function.of.text):
                tested = self.value(expr.arguments[0], context)
                if isinstance(tested, Str):  # /^https?:/.test(url)
                    return self._test_text(tested, "startsWith", "http")
        if isinstance(function, Member):
            of = self.value(function.of, context)
            made = self._method(of, function.name, expr.arguments, context)
            if made is not None:
                return made
            called = self.member(of, function.name)
        else:
            called = self.value(function, context)
        return self.result(called, expr.arguments, context)

    def given(self, arguments: Sequence[Expr], context: Context) -> tuple[Value, ...]:
        return tuple(self.value(argument, context) for argument in arguments)

    def result(self, called: Value, arguments: Sequence[Expr], context: Context) -> Value:
        """What a call gives."""
        first = arguments[0] if arguments else NOTHING_GIVEN
        match called:
            case Fn():
                return self.returned(called, self.given(arguments, context))
            case Verb(client, "create"):
                return Client(self._base(self.value(first, context), "baseURL", client.base))
            case External("openapi-fetch", ""):
                return Client(self._base(self.value(first, context), "baseUrl", None), OPENAPI)
            case Verb() | Client():
                return Var("response", "chained")
            case External() | Global():
                package = called.package if isinstance(called, External) else ""
                name = called.name
                last = name.rpartition(".")[2] or package.rpartition("/")[2]
                if last in _GIVES_FIRST or name in _GIVES_FIRST:
                    return self.value(first, context)
                if last in _GIVES_RESULT:
                    return self.result(self.value(first, context), (), context)
                if name in _AS_TEXT:
                    value = self.value(first, context)
                    if isinstance(value, Str):
                        return value if value.says_something else Str((Var(_shown(first)),))
                    shown = value.name if isinstance(value, Var) else _shown(first)
                    return Str((Var(shown),))
                if name == "caches.open":
                    return Var("cache", "chained")
                shared = self._context(last, first, context) if package in _REACT else None
                return Var(f"{last}()", "chained", None, package or None, shared=shared)
            case Var():
                return Var(f"{called.name}()", "chained", None, called.package)
        return Var("call", "chained")

    def _context(self, function: str, given: Expr, context: Context) -> Shared | None:
        """What `createContext()` makes, and what `useContext(X)` reads."""
        if function == "createContext":
            return Shared()
        if function not in _READS_CONTEXT:
            return None
        state = (self.seen, self._asked, self._decided)  # only its name matters: nothing is taken
        self.seen, self._asked = set(), dict(self._asked)
        of = self.value(given, context)
        self.seen, self._asked, self._decided = state
        shared = of.shared if isinstance(of, Var) else None
        if shared is None or not shared.path or shared.provides or shared.read is not None:
            return None
        return replace(shared, read=())

    def _base(self, config: Value, key: str, other: Value | None) -> Value | None:
        """The address the options of a client say."""
        if isinstance(config, Var):
            return Var(f"{config.name}.{key}", config.why, config.given_to)
        base = self.member(config, key) if isinstance(config, Obj) else NULL
        return other if isinstance(base, Null) else base

    def returned(self, function: Fn, arguments: tuple[Value, ...]) -> Value:
        """What a function of the project returns for these arguments."""
        scope = self.notes[function.path].scopes[function.scope]
        if scope.symbol is not None:
            self.seen.add(scope.symbol)
        if scope.returns is None:
            return Var("nothing", "chained")
        return self.value(scope.returns, self.inside(function, arguments))

    @staticmethod
    def inside(function: Fn, arguments: tuple[Value, ...]) -> Context:
        """The body of a function while it runs."""
        place = (function.path, function.scope)
        frame = Frame(place, arguments, function.this, function.frame)
        return Context(function.path, function.scope, frame)

    def _made(self, of: Value, arguments: Sequence[Expr], context: Context) -> Value:
        """What `new` gives."""
        match of:
            case Cls():
                return Instance(of, self.given(arguments, context))
            case Global("URL"):
                given = self.given(arguments, context)
                return _url(*given[:2])
            case Global(name):
                return Var(f"new {name}", "instance", None, f"global:{name}")
            case External(package, _):
                return Var(f"new {of.full}", "instance", None, package)
        return Var("new", "instance")

    def _method(
        self, of: Value, name: str, arguments: Sequence[Expr], context: Context
    ) -> Value | None:
        """What some methods of the language give; None for any other."""
        if isinstance(of, Str):
            if name in _SAME_TEXT:
                return of
            if name in ("toUpperCase", "toLowerCase"):
                cased = getattr(str, "upper" if name == "toUpperCase" else "lower")
                return Str(tuple(cased(p) if isinstance(p, str) else p for p in of.parts))
            if name == "concat":
                return _text([*of.parts, *_parts(self.given(arguments, context))])
            if name in ("startsWith", "endsWith", "includes") and arguments:
                wanted = self.value(arguments[0], context)
                literal = wanted.literal if isinstance(wanted, Str) else None
                if literal is not None:
                    return self._test_text(of, name, literal)
        if isinstance(of, Var) and name in _SAME_TEXT | {"toUpperCase", "toLowerCase"}:
            return of
        if isinstance(of, Arr) and name == "join":
            separator = self.given(arguments, context)[:1] or (Str((",",)),)
            made: list[str | Var | Edge] = []
            for position, item in enumerate(self.given(of.items, of.context)):
                made += [*(_parts(separator) if position else []), *_parts((item,))]
            return _text(made)
        if isinstance(of, Arr) and name == "filter":
            return of
        if name == "then" and arguments:
            handler = self.value(arguments[0], context)
            if isinstance(handler, Fn) and isinstance(of, Module | Obj):
                return self.returned(handler, (of,))
            return Var("then()", "chained")
        if name in ("catch", "finally") and isinstance(of, Module | Obj):
            return of
        return None

    @staticmethod
    def _test_text(of: Str, name: str, wanted: str) -> Value:
        whole = of.literal
        if whole is not None:
            return Bool(
                {
                    "startsWith": whole.startswith,
                    "endsWith": whole.endswith,
                    "includes": whole.__contains__,
                }[name](wanted)
            )
        first = of.parts[0]
        if name == "startsWith" and isinstance(first, str):
            shared = min(len(first), len(wanted))
            if first[:shared] != wanted[:shared]:
                return Bool(False)
            if len(first) >= len(wanted):
                return Bool(True)
        return Var("condition", "other")


NOTHING_GIVEN = Nothing()


def _shown(expr: Expr) -> str:
    """A name for an expression that has no value."""
    match expr:
        case Name(name) | Member(_, name):
            return name
        case Call(function, _):
            return _shown(function)
        case Other(text):
            return text
    return "value"


def _parts(values: Sequence[Value]) -> list[str | Var | Edge]:
    made: list[str | Var | Edge] = []
    for value in values:
        if isinstance(value, Str):
            made += value.parts
        elif isinstance(value, Var):
            made.append(value)
        elif not isinstance(value, Null | Bool):
            made.append(Var("value", "other"))
    return made


def _text(parts: Sequence[str | Var | Edge]) -> Str:
    made: list[str | Var | Edge] = []
    for part in parts:
        if part == "":
            continue
        if isinstance(part, str) and made and isinstance(made[-1], str):
            made[-1] += part
        else:
            made.append(part)
    return Str(tuple(made))


def _url(path: Value = NULL, base: Value = NULL) -> Value:
    """`new URL("/users", base)`: the path of the first, the host of the second."""
    if not isinstance(path, Str) or isinstance(base, Null):
        return path
    first = path.parts[0] if path.parts else ""
    if isinstance(first, str) and "://" in first:
        return path
    known = base.literal if isinstance(base, Str) else None
    if known is None or "://" not in known:
        return _text([*_parts((base,)), *path.parts])
    scheme, _, rest = known.partition("://")
    host, _, folder = rest.partition("/")
    if isinstance(first, str) and first.startswith("/"):
        return _text([f"{scheme}://{host}", *path.parts])
    return _text([f"{scheme}://{host}/{folder.rpartition('/')[0]}".rstrip("/") + "/", *path.parts])
