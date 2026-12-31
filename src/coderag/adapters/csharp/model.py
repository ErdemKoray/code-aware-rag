"""What a C# file says about its types and values, without its syntax tree (S29).

`_service.Create()` can only be tied to a method when the type of `_service` is known, and that is
written in another file as often as not. Linking gets readings and no source, so reading a file
turns its types, its members and the expressions that can matter into the small records of this
module. They are compared by value, as the readings they are part of. Whatever has no record here
is an `Other`.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

ARRAY, TUPLE = "[]", "()"
CONSTRUCTOR = ".ctor"


@dataclass(frozen=True, slots=True)
class TypeRef:
    """A type as written: `IRepository<User>`; `typeof(IRepository<>)` has arguments without a
    name. `?` is left out."""

    name: str  # with its qualifier: "Shop.Data.IRepository"
    args: tuple["TypeRef", ...] = ()

    @property
    def is_open(self) -> bool:
        return bool(self.args) and all(not arg.name for arg in self.args)

    def __str__(self) -> str:
        if self.name == ARRAY:
            return f"{self.args[0]}[]"
        if self.name == TUPLE:
            return f"({', '.join(map(str, self.args))})"
        if self.is_open:
            return f"{self.name}<{',' * (len(self.args) - 1)}>"
        return f"{self.name}<{', '.join(map(str, self.args))}>" if self.args else self.name


# --- expressions ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Name:
    name: str
    args: tuple[TypeRef, ...] = ()


@dataclass(frozen=True, slots=True)
class This:
    base: bool = False


@dataclass(frozen=True, slots=True)
class Member:
    of: "Expr"
    name: str
    args: tuple[TypeRef, ...] = ()


@dataclass(frozen=True, slots=True)
class Argument:
    value: "Expr"
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Call:
    function: "Expr"
    arguments: tuple[Argument, ...] = ()

    @property
    def name(self) -> str:
        return self.function.name if isinstance(self.function, Name | Member) else ""

    @property
    def types(self) -> tuple[TypeRef, ...]:
        return self.function.args if isinstance(self.function, Name | Member) else ()


@dataclass(frozen=True, slots=True)
class New:
    type: TypeRef | None  # None: `new()`
    arguments: tuple[Argument, ...] = ()


@dataclass(frozen=True, slots=True)
class Cast:
    type: TypeRef
    of: "Expr"


@dataclass(frozen=True, slots=True)
class Await:
    of: "Expr"


@dataclass(frozen=True, slots=True)
class TypeOf:
    type: TypeRef


@dataclass(frozen=True, slots=True)
class Text:
    value: str


@dataclass(frozen=True, slots=True)
class Join:
    """An interpolated string or a sum."""

    parts: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Choice:
    """One of several values: `a ? b : c`, `a ?? b`, a switch."""

    options: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Items:
    """An array or a collection written in place."""

    items: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Item:
    of: "Expr"


@dataclass(frozen=True, slots=True)
class Lambda:
    scope: int


@dataclass(frozen=True, slots=True)
class Query:
    """`from u in db.Users ... select u`: a sequence of what is selected."""

    scope: int
    selected: "Expr"


@dataclass(frozen=True, slots=True)
class Other:
    text: str = ""


Expr = (
    Name
    | This
    | Member
    | Call
    | New
    | Cast
    | Await
    | TypeOf
    | Text
    | Join
    | Choice
    | Items
    | Item
    | Lambda
    | Query
    | Other
)


# --- definitions ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Attribute:
    name: str  # without its qualifier and without "Attribute"
    arguments: tuple[Argument, ...]
    first_line: int
    last_line: int


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    type: TypeRef | None
    optional: bool = False
    many: bool = False  # `params`
    this: bool = False  # what an extension method extends
    default: Expr | None = None
    attributes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Value:
    """A field, a property, a variable or a parameter: its type, its value, or both."""

    type: TypeRef | None = None  # None: `var`
    value: Expr | None = None
    each: bool = False  # `foreach (var x in value)`
    place: int | None = None  # of a parameter of a lambda without types: its position
    fixed: bool = False  # const, or static readonly
    scope: int | None = None  # where the value is written, if not where the name is
    static: bool = False
    line: int = 0  # of the name of a field or a property


@dataclass(frozen=True, slots=True)
class LocalFunction:
    method: int


Returned = tuple[int, Expr]  # (scope, value)


@dataclass(frozen=True, slots=True, kw_only=True)
class Scope:
    """A type, a function, a lambda or a block; the first scope of a file is its top level."""

    parent: int | None = None
    method: int | None = None  # the function whose body it is
    type: int | None = None  # the type whose members it holds
    is_lambda: bool = False
    values: Mapping[str, Value | LocalFunction] = field(default_factory=dict)
    returns: tuple[Returned, ...] = ()  # of a lambda
    given_to: tuple[Call, int, int] | None = None  # of a lambda: (call, its scope, position)


@dataclass(frozen=True, slots=True, kw_only=True)
class MethodNote:
    name: str  # `.ctor` for a constructor
    symbol: str  # the id of its symbol, or of the one around it
    own: bool  # whether the symbol is its own
    type: int | None  # the type it is in
    params: tuple[Param, ...] = ()
    generics: tuple[str, ...] = ()
    constraints: Mapping[str, tuple[TypeRef, ...]] = field(default_factory=dict)
    returned: TypeRef | None = None
    modifiers: tuple[str, ...] = ()
    attributes: tuple[Attribute, ...] = ()
    scope: int = 0
    returns: tuple[Returned, ...] = ()
    first_line: int = 1
    name_line: int = 1
    local: bool = False
    has_body: bool = True

    @property
    def extends(self) -> Param | None:
        return self.params[0] if self.params and self.params[0].this else None


@dataclass(frozen=True, slots=True, kw_only=True)
class TypeNote:
    name: str
    symbol: str
    own: bool
    scope: int
    kind: str  # "class", "interface", "struct", "enum"
    namespace: str
    outer: int | None = None
    generics: tuple[str, ...] = ()
    constraints: Mapping[str, tuple[TypeRef, ...]] = field(default_factory=dict)
    bases: tuple[TypeRef, ...] = ()
    modifiers: tuple[str, ...] = ()
    attributes: tuple[Attribute, ...] = ()
    primary: tuple[Param, ...] = ()  # the parameters of a primary constructor
    members: Mapping[str, Value] = field(default_factory=dict)  # fields and properties
    record: bool = False


@dataclass(frozen=True, slots=True)
class Using:
    name: str
    alias: str | None = None
    type: TypeRef | None = None  # what an alias stands for
    static: bool = False
    everywhere: bool = False  # `global using`


# --- places --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class Site:
    """A call or a `new` as it stands in the file."""

    scope: int
    expr: Call | New
    begin: int  # the first line of the whole expression
    first_line: int  # the line on which the name of what is called stands
    last_line: int
    owner: str  # the id of the symbol it is written in
    text: str  # what is called, as written
    after: tuple[str, ...] = ()  # the names that follow in the chain
    assigned: Expr | None = None  # `call.State = value`
    kept: bool = False  # it is only stored in a field or a property


@dataclass(frozen=True, slots=True, kw_only=True)
class Use:
    """A name that can hold something, and what is done with it: `db.Users.Where(...)`."""

    scope: int
    expr: Name | Member
    begin: int
    line: int
    owner: str
    after: tuple[str, ...] = ()
    kept: bool = False
    target: bool = False  # `db.Users = value`


@dataclass(frozen=True, slots=True, kw_only=True)
class CSharpNotes:
    """What linking wants to know of a file."""

    usings: tuple[Using, ...]
    namespaces: tuple[str, ...]
    types: tuple[TypeNote, ...]
    methods: tuple[MethodNote, ...]
    scopes: tuple[Scope, ...]
    sites: tuple[Site, ...]
    uses: tuple[Use, ...]
    calls: Mapping[tuple[str, str], tuple[int, ...]]  # (owner, text) of a reference -> sites
