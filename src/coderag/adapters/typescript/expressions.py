"""What a file of TypeScript or JavaScript says about its values, without its syntax tree (S28).

A URL is seldom written where the request is sent: `fetch(url)`, `request("/users")`, a `baseURL` in
another file. Linking has to follow the values, but it gets readings and no source. So reading a
file turns the expressions that can matter into the small records of this module: what each
function calls a name, what it returns and what it calls. Whatever has no record here is an `Other`.

The records are compared by value, as the readings they are part of.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Text:
    value: str


@dataclass(frozen=True, slots=True)
class Flag:
    value: bool


@dataclass(frozen=True, slots=True)
class Nothing:
    """`undefined` and `null`."""


@dataclass(frozen=True, slots=True)
class Name:
    name: str


@dataclass(frozen=True, slots=True)
class Param:
    """What a function is given at a position."""

    scope: int
    position: int
    name: str
    rest: bool = False


@dataclass(frozen=True, slots=True)
class From:
    """A name of another module; `name` is None for the module itself."""

    module: str
    name: str | None


@dataclass(frozen=True, slots=True)
class Member:
    of: "Expr"
    name: str


@dataclass(frozen=True, slots=True)
class Item:
    of: "Expr"
    index: "Expr"
    # `const [page, setPage] = ...`: its name, when something stands beside it that can set it
    state: str | None = None


@dataclass(frozen=True, slots=True)
class Join:
    """A template string or a sum."""

    parts: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Either:
    left: "Expr"
    right: "Expr"
    operator: str  # "||", "??" or "&&"


@dataclass(frozen=True, slots=True)
class If:
    test: "Expr"
    then: "Expr"
    other: "Expr"


@dataclass(frozen=True, slots=True)
class Same:
    left: "Expr"
    right: "Expr"


@dataclass(frozen=True, slots=True)
class Not:
    of: "Expr"


@dataclass(frozen=True, slots=True)
class Call:
    function: "Expr"
    arguments: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class New:
    function: "Expr"
    arguments: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Object:
    entries: tuple[tuple[str | None, "Expr"], ...]  # None: `...value`


@dataclass(frozen=True, slots=True)
class Array:
    items: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Function:
    scope: int


@dataclass(frozen=True, slots=True)
class Class:
    index: int


@dataclass(frozen=True, slots=True)
class Within:
    """A value that is written in another scope of the file than the name that has it."""

    scope: int
    of: "Expr"


@dataclass(frozen=True, slots=True)
class First:
    """What a name holds until code that runs at another time gives it something else."""

    of: "Expr"
    name: str


@dataclass(frozen=True, slots=True)
class Other:
    text: str


Expr = (
    Text
    | Flag
    | Nothing
    | Name
    | Param
    | From
    | Member
    | Item
    | Join
    | Either
    | If
    | Same
    | Not
    | Call
    | New
    | Object
    | Array
    | Function
    | Class
    | Within
    | First
    | Other
)
NOTHING = Nothing()


MOST_PARTS = 300  # of what a value is made of again and again: `text += "..."`


def in_place_of(expr: Expr, name: Expr, held: Expr) -> Expr:
    """An expression with what a name held until then where it says the name: `url = url + "/all"`.

    A function in it is left as it is; it runs later."""

    def put(one: Expr) -> Expr:
        return in_place_of(one, name, held)

    if expr == name:
        return held
    match expr:
        case Member(of, member):
            return Member(put(of), member)
        case Item(of, index, state):
            return Item(put(of), put(index), state)
        case Join(parts):
            return Join(tuple(put(part) for part in parts))
        case Either(left, right, operator):
            return Either(put(left), put(right), operator)
        case If(test, then, other):
            return If(put(test), put(then), put(other))
        case Same(left, right):
            return Same(put(left), put(right))
        case Not(of):
            return Not(put(of))
        case Call(function, arguments):
            return Call(put(function), tuple(put(argument) for argument in arguments))
        case New(function, arguments):
            return New(put(function), tuple(put(argument) for argument in arguments))
        case Object(entries):
            return Object(tuple((key, put(value)) for key, value in entries))
        case Array(items):
            return Array(tuple(put(item) for item in items))
    return expr


def is_small(expr: Expr) -> bool:
    """Whether an expression has at most `MOST_PARTS` parts."""
    left, seen = [expr], 0
    while left:
        seen += 1
        if seen > MOST_PARTS:
            return False
        one = left.pop()
        for held in (getattr(one, slot) for slot in one.__slots__):
            for part in held if isinstance(held, tuple) else (held,):
                inner = part[1] if isinstance(part, tuple) else part  # an entry of an object
                if isinstance(inner, Expr):
                    left.append(inner)
    return True


def dotted(text: str) -> Expr:
    """`users.save` as an expression."""
    first, *others = text.split(".")
    made: Expr = Name(first)
    for name in others:
        made = Member(made, name)
    return made


@dataclass(frozen=True, slots=True, kw_only=True)
class Scope:
    """A function, or the module (the first scope of a file)."""

    parent: int | None = None
    symbol: str | None = None  # the id of the symbol that is this function
    within: int | None = None  # the class whose `this` it sees
    values: Mapping[str, Expr] = field(default_factory=dict)
    returns: Expr | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ClassNote:
    symbol: str | None
    scope: int  # the scope it is written in
    base: Expr | None = None
    constructor: int | None = None  # its scope
    members: Mapping[str, Expr] = field(default_factory=dict)  # fields and methods
    assigned: Mapping[str, Expr] = field(default_factory=dict)  # this.x = ... in the constructor
    types: Mapping[str, str] = field(default_factory=dict)  # of its fields, where one is written


@dataclass(frozen=True, slots=True)
class Site:
    """A call as it stands in the file. A tag, `<Form path="/users" />`, is one too: a call of the
    component with an object."""

    scope: int
    call: Call | New
    first_line: int
    last_line: int
    start: int  # byte
    owner: str  # the id of the symbol it is written in
    text: str  # what is called, as written
    is_tag: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ScriptNotes:
    """What linking wants to know of a file."""

    scopes: tuple[Scope, ...]
    classes: tuple[ClassNote, ...] = ()
    sites: tuple[Site, ...] = ()
    exports: Mapping[str, Expr] = field(default_factory=dict)
    stars: tuple[str, ...] = ()  # export * from "..."
    names: tuple[tuple[int, Expr], ...] = ()  # (scope, name) of each reference, in their order
    defaults: tuple[tuple[Expr, Expr], ...] = ()  # X.defaults.baseURL = ...: (X, the value)
