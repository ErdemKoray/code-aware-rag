"""The records of the adapter contract (S25, docs/adapters.md): what a file and a project hold, in
words that no language and no framework owns.

Three layers: symbols (what is defined), references and imports (names used, tied to definitions
when a project is linked) and facts (endpoints, API calls, bindings, data access). This module
imports nothing of the program, so everything else can use it.
"""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from typing import ClassVar, Self

CONTRACT_VERSION = "1.4"
MODULE = "<module>"  # the qualified name of the symbol that owns the module-level code of a file

# How a name was resolved. The first four are answers, the others say why there is none.
RESOLVED = ("symbol", "builtin", "stdlib", "external")
UNRESOLVED = (
    "instance",  # response.json(): depends on what the variable is
    "local",  # callback(x), or a nested function: a name of the enclosing function
    "variable",  # handler(x): a module variable
    "chained",  # a.b().c()
    "other",  # x[0](), "text".join(x)
    "unknown",  # a name that is nowhere in sight
    "self",  # self.x or cls.x that the class and its bases do not define
    "super",  # super().x that the bases do not define
    "import",  # tied to the repository (an import of its modules, a member of its classes) but
    # not defined there
    "expression",  # what is written is no name, such as partial(f, 1)
    "none",  # nothing to resolve: a bare Depends() without an annotation
    "mediator",  # Send(command): what handles it is found by the type at run time (since 1.3)
    "type_parameter",  # T.Map(app): depends on what the caller puts there (since 1.3)
)
RESOLUTIONS = RESOLVED + UNRESOLVED


@dataclass(frozen=True, slots=True)
class Ref:
    """A name as written, and where it leads."""

    name: str
    resolution: str | None = None  # None until the project is linked
    target: str | None = None  # the id of a symbol, when the resolution is "symbol"
    external: str | None = None  # the full name of something outside the repository
    # Since 1.3: ids of other definitions that can be meant, in a fixed order, and how they were
    # found: "di" (what the container gives for an interface), "implementation" (what implements
    # it), "mediator" (what handles the message), "overload" or "either" (one of several cases).
    # Since 1.4: "provider" (what the Providers of a React context give).
    candidates: tuple[str, ...] = ()
    through: str | None = None

    def __post_init__(self) -> None:
        if bool(self.candidates) != (self.through is not None):
            raise ValueError("candidates say how they were found")
        if not self.name:
            raise ValueError("a reference needs the name that is written")
        if self.resolution is not None and self.resolution not in RESOLUTIONS:
            raise ValueError(f"unknown resolution {self.resolution!r}")
        if (self.resolution == "symbol") != (self.target is not None):
            raise ValueError("a target, and only a target, is resolved as a symbol")


@dataclass(frozen=True, slots=True)
class Location:
    """Lines of a file: 1-based and inclusive, as a citation names them."""

    path: str  # relative to the repository root, "/" separated
    start_line: int
    end_line: int

    def __post_init__(self) -> None:
        if not 1 <= self.start_line <= self.end_line:
            raise ValueError(f"invalid line range {self.start_line}-{self.end_line}")


# --- symbols, imports, references ----------------------------------------------------------------


class SymbolKind(StrEnum):
    MODULE = "module"
    FUNCTION = "function"
    METHOD = "method"
    CLASS = "class"
    INTERFACE = "interface"
    STRUCT = "struct"
    ENUM = "enum"
    ALIAS = "alias"  # a module-level name that stands for a type with facts in it
    CONDITIONAL = "conditional"  # a definition inside an if or a try


@dataclass(frozen=True, slots=True, kw_only=True)
class Symbol:
    """A definition. Its lines include decorators, attributes and annotations."""

    id: str
    path: str
    qualname: str
    kind: SymbolKind
    start_line: int
    end_line: int
    signature: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = ()
    chunk_id: str | None = None
    held_in: str | None = None  # the chunk it stands in, when it has none of its own (since 1.2)

    @property
    def name(self) -> str:
        return self.qualname.rsplit(".", 1)[-1]


def symbol_id(path: str, qualname: str, occurrence: int = 1) -> str:
    """`path::qualname`, and `#2`, `#3` for further definitions of the name, in source order."""
    return f"{path}::{qualname}" + (f"#{occurrence}" if occurrence > 1 else "")


@dataclass(frozen=True, slots=True)
class Import:
    """One name bound by an import statement."""

    path: str
    scope: str | None  # qualified name of the symbol it is in; None at module level
    name: str  # the name it binds
    module: str | None  # absolute module; None when it climbs out of the repository
    imported: str | None  # the name taken from the module; None for the module itself
    level: int  # of a relative import: how many levels up
    line: int
    written: str = ""  # the module as written
    target_path: str | None = None  # the file of the repository it leads to; filled by link


class ReferenceKind(StrEnum):
    CALL = "call"
    BASE = "base"
    PASSED = "passed"  # a function given to something else by its name: `queryFn: getUsers` (1.2)


@dataclass(frozen=True, slots=True, kw_only=True)
class Reference:
    """A name used by a symbol: something it calls or passes on, or a base of a
    class."""

    kind: ReferenceKind
    owner: str  # the id of the symbol
    ref: Ref
    line: int
    text: str  # as written: `Generic[T]` where the name to resolve is `Generic`
    hint: str | None = None  # what the file itself says about the name, in the adapter's words
    position: int = 0  # of a base: its place in the list


# --- URL paths -----------------------------------------------------------------------------------

_VARIABLE = "{}"
_CATCH_ALL = "{**}"
_PARAMETER_NAME = re.compile(r"\**([^:=?*]*)")
_MAY_BE_MISSING = re.compile(r"/\{[^{}/]*(?:\?|=[^{}]*)\}/*$")  # {id?}, {id:int?}, {page=1}


@dataclass(frozen=True, slots=True)
class UrlPath:
    """The path of a URL in a form that both ends of a request share."""

    raw: str  # as written
    template: str  # variables as {}, a catch-all as {**}; starts with "/", never ends with it
    params: tuple[str, ...] = ()  # the names of the variables, in order

    @classmethod
    def of(cls, raw: str) -> Self:
        """Read a path whose variables stand in braces: `/users/{id}`, `{id:int}`, `{**rest}`.

        Another way to write variables (`:id`, `${id}`) is put in braces by its extractor. A brace
        that is never closed is taken as text.
        """
        out: list[str] = []
        params: list[str] = []
        position = 0
        while position < len(raw):
            end = _closing(raw, position) if raw[position] == "{" else None
            if end is None:
                out.append(raw[position])
                position += 1
                continue
            inside = raw[position + 1 : end].strip()
            match = _PARAMETER_NAME.match(inside)
            params.append(match.group(1).strip() if match else inside)
            catch_all = inside.startswith("*") or inside.partition(":")[2].strip() == "path"
            out.append(_CATCH_ALL if catch_all else _VARIABLE)
            position = end + 1
        return cls(raw, "/" + "".join(out).strip("/"), tuple(params))

    @property
    def shorter(self) -> str | None:
        """The template without its last variable, when that one may be missing (`/users/{id?}`,
        since 1.4)."""
        if _MAY_BE_MISSING.search(f"/{self.raw}") is None:
            return None
        return self.template.rpartition("/")[0] or "/"


def _closing(text: str, start: int) -> int | None:
    """Where the brace opened at `start` is closed; a constraint like {id:[0-9]{3}} has its own."""
    depth = 0
    for position in range(start, len(text)):
        if text[position] == "{":
            depth += 1
        elif text[position] == "}":
            depth -= 1
            if depth == 0:
                return position
    return None


# --- facts ---------------------------------------------------------------------------------------


class Concept(StrEnum):
    ENDPOINT = "endpoint"
    API_CALL = "api_call"
    BINDING = "binding"
    DATA_ACCESS = "data_access"
    MOUNT = "mount"  # a helper of endpoints and API calls: a prefix for everything on a group
    UI_UNIT = "ui_unit"  # since 1.2
    UI_ROUTE = "ui_route"  # since 1.2
    PROXY = "proxy"  # since 1.4: a helper of API calls: what stands between browser and server


class Confidence(StrEnum):
    HIGH = "high"  # the syntax itself says so
    MEDIUM = "medium"  # recognised by its spelling, the type behind it was not checked
    LOW = "low"  # part of it is unknown


class Role(StrEnum):
    REQUIRE = "require"  # the owner asks for it
    PROVIDE = "provide"  # it is registered as a supplier


class UiRole(StrEnum):
    COMPONENT = "component"
    HOOK = "hook"


class Operation(StrEnum):
    READ = "read"
    WRITE = "write"
    DELETE = "delete"
    DECLARE = "declare"  # a collection is tied to its entity here
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True)
class Fact:
    """What the facts of every concept say. The id and the owner are given by the language
    adapter: an extractor leaves them empty."""

    concept: ClassVar[Concept]

    location: Location
    framework: str  # the name of the extractor that found it
    confidence: Confidence
    id: str = ""
    owner: str | None = None  # the id of the symbol it is written in
    derived_from: tuple[str, ...] = ()  # ids of the facts and symbols it follows from

    def refs(self) -> dict[str, Ref]:
        """The names in it, by field."""
        found = {field.name: getattr(self, field.name) for field in fields(self)}
        return {name: value for name, value in found.items() if isinstance(value, Ref)}

    def says(self) -> tuple[str, ...]:
        """What it says, without where it stands and what its names were resolved to: what its id
        is made from, and without its candidates. Every field of a concept that has a value counts,
        so two facts that differ have two ids, and a field that is added later changes no id until
        it is filled."""
        common = {field.name for field in fields(Fact)} | {"candidates"}
        parts = [self.framework]
        for field in fields(self):
            if field.name in common:
                continue
            value = getattr(self, field.name)
            if value is None:
                continue
            if isinstance(value, Ref):
                value = value.name
            elif isinstance(value, UrlPath):
                value = value.raw
            parts.append(f"{field.name}={value}")
        return tuple(parts)


def _check_method(method: str) -> None:
    if not method or method != method.upper():
        raise ValueError(f"a method must be upper case, got {method!r}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Endpoint(Fact):
    """Something that answers requests. One record per HTTP method."""

    concept: ClassVar[Concept] = Concept.ENDPOINT

    method: str  # "GET", ..., "WEBSOCKET" or "ANY"
    path: UrlPath
    handler: Ref
    group: Ref | None = None  # the router, app or controller it is registered on
    prefix_complete: bool = False  # False: another file may add a prefix
    request_type: Ref | None = None
    response_type: Ref | None = None
    # Since 1.3. Other paths of which only one is real; two that are both served are two endpoints.
    candidates: tuple[UrlPath, ...] = ()
    open: str | None = None  # why the path is not known, or not all of it

    def __post_init__(self) -> None:
        _check_method(self.method)


@dataclass(frozen=True, slots=True)
class Address:
    """A request as its receiver sees it: one that a call can send in place of its own (1.4)."""

    method: str | None
    path: UrlPath
    host: str | None = None
    prefix_complete: bool | None = None

    def __post_init__(self) -> None:
        if self.method is not None:
            _check_method(self.method)


@dataclass(frozen=True, slots=True, kw_only=True)
class ApiCall(Fact):
    """A request to an endpoint. One call is one record, whatever it can ask for."""

    concept: ClassVar[Concept] = Concept.API_CALL

    client: str  # "fetch", "axios", "httpx", ...
    method: str | None = None  # None when it cannot be read
    path: UrlPath | None = None  # None when the URL is computed
    host: str | None = None
    base: Ref | None = None  # the client object or the function of the project it goes through
    request_type: Ref | None = None
    # Since 1.2. False: a base that is not written may stand before the path; None: not said.
    prefix_complete: bool | None = None
    open: str | None = None  # why there is no path: "parameter", "computed", ...
    # Since 1.4. What the call can ask for instead: the other case of a condition, the address it
    # has on the server. Its own address is the one of the browser, else the one written first.
    candidates: tuple[Address, ...] = ()

    def __post_init__(self) -> None:
        if self.method is not None:
            _check_method(self.method)


@dataclass(frozen=True, slots=True, kw_only=True)
class Binding(Fact):
    """Who supplies what is asked for."""

    concept: ClassVar[Concept] = Concept.BINDING

    role: Role
    mechanism: str  # "fastapi.Depends", "aspnet.services", "constructor", ...
    key: Ref | None = None  # what is asked for or registered
    provider: Ref | None = None  # what supplies it
    lifetime: str | None = None
    via: str | None = None  # how it is written, in the extractor's words
    open: str | None = None  # why the key or the provider is not known (since 1.3)


@dataclass(frozen=True, slots=True, kw_only=True)
class DataAccess(Fact):
    """A use of a store."""

    concept: ClassVar[Concept] = Concept.DATA_ACCESS

    operation: Operation
    entity: Ref | None = None  # the class of what is stored
    collection: str | None = None  # the set or table as written
    store: Ref | None = None  # the context, session or repository it goes through
    # Since 1.3. What kind of use it is, in the extractor's words; None: the store is named here.
    via: str | None = None
    open: str | None = None  # why there is no entity: "type_parameter", ...
    candidates: tuple[str, ...] = ()  # ids of the entities it is used with, when it is one of them


@dataclass(frozen=True, slots=True, kw_only=True)
class Mount(Fact):
    """A prefix that applies to everything on a group."""

    concept: ClassVar[Concept] = Concept.MOUNT

    prefix: UrlPath
    target: Ref  # what gets the prefix
    group: Ref | None = None  # what it is mounted on


@dataclass(frozen=True, slots=True, kw_only=True)
class Proxy(Fact):
    """Something between the browser and the server that sends requests on, such as the development
    server of a front end (since 1.4). It counts for the calls of the files beside it and below."""

    concept: ClassVar[Concept] = Concept.PROXY

    prefix: UrlPath  # the paths it takes begin with this
    target: UrlPath | None = None  # what it puts in the place of the prefix
    host: str | None = None  # where it sends them, when that is written
    open: str | None = None  # why the target is not known


@dataclass(frozen=True, slots=True, kw_only=True)
class UiUnit(Fact):
    """A definition that makes a part of the user interface, or that such a part is made with."""

    concept: ClassVar[Concept] = Concept.UI_UNIT

    name: str
    role: UiRole


@dataclass(frozen=True, slots=True, kw_only=True)
class UiRoute(Fact):
    """An address of the front end and what is shown there."""

    concept: ClassVar[Concept] = Concept.UI_ROUTE

    path: UrlPath
    component: Ref | None = None  # None: only what stands around the routes below it


def _final[F: Fact](facts: Iterable[Fact], kind: type[F]) -> list[F]:
    own = [fact for fact in facts if isinstance(fact, kind)]
    better = {(source, fact.location) for fact in own for source in fact.derived_from}
    return [fact for fact in own if (fact.id, fact.location) not in better]


def final_calls(facts: Iterable[Fact]) -> list[ApiCall]:
    """The API calls without those that another one says better: a call whose URL needs a second
    file is given as it is written and, derived from that, as the project shows it."""
    return _final(facts, ApiCall)


def final_endpoints(facts: Iterable[Fact]) -> list[Endpoint]:
    """The endpoints without those that others say better: a route whose prefix is in another file
    is given as it is written and, derived from that, with each whole path it has (since 1.4)."""
    return _final(facts, Endpoint)


@dataclass(frozen=True, slots=True)
class Extracted:
    """A fact as an extractor finds it. `unit` is where the definition starts (a byte offset)
    whose decorators or signature declare the fact; None when it is part of ordinary code."""

    fact: Fact
    unit: int | None = None


def number_facts(facts: Iterable[Fact], taken: Iterable[str] = ()) -> list[Fact]:
    """The facts with their ids. An id is made from the concept, the owner and what the fact says,
    never from lines; facts that are otherwise the same are numbered in the order they come."""
    used = set(taken)
    numbered = []
    for fact in facts:
        payload = "\0".join((fact.location.path, fact.owner or "", *fact.says()))
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
        base = chosen = f"{fact.concept.value}:{digest}"
        occurrence = 1
        while chosen in used:
            occurrence += 1
            chosen = f"{base}-{occurrence}"
        used.add(chosen)
        numbered.append(replace(fact, id=chosen))
    return numbered
