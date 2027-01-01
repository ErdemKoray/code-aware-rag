"""What a file of Python says about its values, without its syntax tree (S30).

The path of a route is seldom written in one place: the prefix of its router stands in another
file, in a constant or in the settings, and `include_router` can be in a loop or in a function.
Linking has to follow the values, but it gets readings and no source. So reading a file turns the
expressions that can matter into the small records of this module: what each name is set to, what
each function returns, and the calls an extractor asks for. Whatever has no record here is an
`Other`.

The records are compared by value, as the readings they are part of.
"""

import ast
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from coderag.adapters.python.syntax import FunctionNode, dotted_name

_DEEPEST = 60  # an expression nested deeper than this is an `Other`
_LARGEST = 10**9
_PROPERTIES = frozenset({"property", "cached_property"})


@dataclass(frozen=True, slots=True)
class Text:
    """A text, or a number as its digits: `f"/v{VERSION}"`."""

    value: str


@dataclass(frozen=True, slots=True)
class Nothing:
    """`None`."""


@dataclass(frozen=True, slots=True)
class Name:
    name: str
    line: int  # where it is read: a name can be set to one thing after the other


@dataclass(frozen=True, slots=True)
class Member:
    of: "Expr"
    name: str


@dataclass(frozen=True, slots=True)
class Item:
    of: "Expr"
    index: "Expr"


@dataclass(frozen=True, slots=True)
class Join:
    """An f-string or a sum."""

    parts: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Either:
    """`a or b`: the first one that is something."""

    options: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class If:
    test: "Expr"
    then: "Expr"
    other: "Expr"


@dataclass(frozen=True, slots=True)
class Call:
    function: "Expr"
    arguments: tuple["Expr", ...]
    named: tuple[tuple[str, "Expr"], ...]
    line: int
    column: int

    def argument(self, position: int, name: str) -> "Expr | None":
        """An argument that can be given by its place or by its name."""
        if position < len(self.arguments):
            return self.arguments[position]
        return dict(self.named).get(name)


@dataclass(frozen=True, slots=True)
class Items:
    """A list, a tuple or a set."""

    items: tuple["Expr", ...]


@dataclass(frozen=True, slots=True)
class Pairs:
    """A dictionary."""

    pairs: tuple[tuple["Expr", "Expr"], ...]


@dataclass(frozen=True, slots=True)
class Defined:
    """A function or a class of the file."""

    scope: int


@dataclass(frozen=True, slots=True)
class Within:
    """A value that is written in another scope than the one that has it: `self.router = ...`."""

    scope: int
    of: "Expr"


@dataclass(frozen=True, slots=True)
class Other:
    pass


Expr = (
    Text
    | Nothing
    | Name
    | Member
    | Item
    | Join
    | Either
    | If
    | Call
    | Items
    | Pairs
    | Defined
    | Within
    | Other
)
OTHER = Other()
Pattern = str | tuple["Pattern", ...]  # what a loop names: `router`, or `(path, (router, tag))`


class ScopeKind(StrEnum):
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    annotation: str | None = None  # when it is a name
    default: Expr | None = None
    by_name: bool = False  # it can only be given by its name


@dataclass(frozen=True, slots=True)
class Assigned:
    """`name = value`."""

    name: str
    line: int  # the last line of the statement: the name has the value from there on
    value: Expr
    sure: bool = True  # False inside an `if`, a `try` or a loop
    in_loop: bool = False


@dataclass(frozen=True, slots=True)
class Loop:
    """`for names in of:`"""

    names: Pattern
    of: Expr


@dataclass(frozen=True, slots=True)
class Scope:
    """A module, a class or a function."""

    kind: ScopeKind
    name: str
    outer: int | None
    symbol: str | None  # the qualified name of the symbol its imports belong to
    parameters: tuple[Parameter, ...] = ()
    assigned: tuple[Assigned, ...] = ()
    attributes: tuple[Assigned, ...] = ()  # of a class: what its methods set on `self`
    returns: tuple[Expr, ...] = ()
    bases: tuple[Expr, ...] = ()
    this: str | None = None  # of a method: what it calls its object
    is_property: bool = False


@dataclass(frozen=True, slots=True)
class Site:
    """A call an extractor asked for, and where it is written."""

    scope: int
    loops: tuple[Loop, ...]  # around it, the outer one first
    call: Call
    line: int
    end_line: int
    decorates: str | None = None  # the function it stands above


@dataclass(frozen=True, slots=True)
class FileValues:
    scopes: tuple[Scope, ...] = ()  # the module is the first one
    sites: tuple[Site, ...] = ()


def shown(expr: Expr) -> str:
    """An expression as a reader would name it."""
    match expr:
        case Name(name=name):
            return name
        case Member(of=of, name=name):
            return f"{shown(of)}.{name}"
        case Call(function=function):
            return f"{shown(function)}()"
        case Item(of=of):
            return f"{shown(of)}[]"
    return "..."


# --- expressions ----------------------------------------------------------------------------------


def expression(node: ast.AST | None, depth: int = 0) -> Expr:
    """The record of an expression."""
    if node is None or depth > _DEEPEST:
        return OTHER

    def read(inner: ast.AST | None) -> Expr:
        return expression(inner, depth + 1)

    match node:
        case ast.Constant(value=str() as text):
            return Text(text)
        case ast.Constant(value=None):
            return Nothing()
        case ast.Constant(value=int() as number) if not isinstance(number, bool):
            return Text(str(number)) if abs(number) < _LARGEST else OTHER
        case ast.Name(id=name):
            return Name(name, node.lineno)
        case ast.Attribute(value=of, attr=name):
            return Member(read(of), name)
        case ast.Subscript(value=of, slice=index):
            return Item(read(of), read(index))
        case ast.JoinedStr(values=values):
            return Join(tuple(map(read, values)))
        case ast.BinOp(op=ast.Add()):
            return Join(tuple(map(read, summands(node))))
        case ast.BoolOp(op=ast.Or(), values=values):
            return Either(tuple(map(read, values)))
        case ast.IfExp(test=test, body=then, orelse=other):
            return If(read(test), read(then), read(other))
        case ast.Call(func=function, args=arguments, keywords=keywords):
            named = tuple((word.arg, read(word.value)) for word in keywords if word.arg)
            place = node.lineno, node.col_offset
            return Call(read(function), tuple(map(read, arguments)), named, *place)
        case ast.List(elts=items) | ast.Tuple(elts=items) | ast.Set(elts=items):
            return Items(tuple(map(read, items)))
        case ast.Dict(keys=keys, values=values):
            return Pairs(tuple((read(k), read(v)) for k, v in zip(keys, values, strict=True)))
        case ast.FormattedValue(value=value) | ast.Await(value=value) | ast.NamedExpr(value=value):
            return read(value)
    return OTHER


def summands(node: ast.expr) -> list[ast.expr]:
    """The parts of `a + b + c`: a long text can be a sum of hundreds of them."""
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        parts.append(node.right)
        node = node.left
    return [node, *reversed(parts)]


# --- files ----------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Open:
    """A scope that is being read."""

    kind: ScopeKind
    name: str
    outer: int | None
    symbol: str | None
    parameters: tuple[Parameter, ...] = ()
    bases: tuple[Expr, ...] = ()
    this: str | None = None
    is_property: bool = False
    assigned: list[Assigned] = field(default_factory=list)
    attributes: list[Assigned] = field(default_factory=list)
    returns: list[Expr] = field(default_factory=list)

    def closed(self) -> Scope:
        return Scope(
            self.kind,
            self.name,
            self.outer,
            self.symbol,
            self.parameters,
            tuple(self.assigned),
            tuple(self.attributes),
            tuple(self.returns),
            self.bases,
            self.this,
            self.is_property,
        )


@dataclass(frozen=True, slots=True)
class _Place:
    """Where a statement stands."""

    scope: int
    loops: tuple[Loop, ...] = ()
    sure: bool = True
    # Whether a definition here is a symbol of its own: directly in a module or a class.
    direct: bool = True


# Whether an extractor wants a call; the second argument says that it stands above a definition.
Wanted = Callable[[ast.Call, bool], bool]
# Is given the expressions of a file, each with its scope and the loops around it.
Seen = Callable[[ast.expr, int, tuple[Loop, ...]], None]


def read_values(
    tree: ast.Module, wanted: Wanted | None = None, seen: Seen | None = None
) -> FileValues:
    """The values of a file, and the calls in it that are `wanted`."""
    reader = _Reader(wanted, seen)
    reader.read(tree)
    return FileValues(tuple(scope.closed() for scope in reader.scopes), tuple(reader.sites))


class _Reader:
    def __init__(self, wanted: Wanted | None, seen: Seen | None) -> None:
        self.scopes: list[_Open] = [_Open(ScopeKind.MODULE, "", None, None)]
        self.sites: list[Site] = []
        self._wanted = wanted
        self._seen = seen

    def read(self, tree: ast.Module) -> None:
        self._body(tree.body, _Place(0))

    def _body(self, body: list[ast.stmt], place: _Place) -> None:
        for statement in body:
            self._statement(statement, place)

    def _statement(self, statement: ast.stmt, place: _Place) -> None:
        scope = self.scopes[place.scope]
        inside = _Place(place.scope, place.loops, False, False)
        match statement:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self._function(statement, place)
                return
            case ast.ClassDef():
                self._class(statement, place)
                return
            case ast.Assign(targets=targets, value=value):
                for target in targets:
                    self._assign(target, value, statement, place)
            case ast.AnnAssign(target=target, value=value) if value is not None:
                self._assign(target, value, statement, place)
            case ast.AugAssign(target=target):
                self._assign(target, None, statement, place)
            case ast.Return(value=value):
                scope.returns.append(expression(value) if value is not None else Nothing())
            case ast.For(target=target, iter=of) | ast.AsyncFor(target=target, iter=of):
                loops = (*place.loops, Loop(pattern(target), expression(of)))
                self._sites(statement, place)
                self._body(statement.body, _Place(place.scope, loops, False, False))
                self._body(statement.orelse, inside)
                return
            case ast.With() | ast.AsyncWith():
                self._sites(statement, place)
                within = _Place(place.scope, place.loops, place.sure, False)
                self._body(statement.body, within)
                return
        self._sites(statement, place)
        for name in ("body", "orelse", "finalbody"):
            self._body(getattr(statement, name, None) or [], inside)
        for part in (*getattr(statement, "handlers", ()), *getattr(statement, "cases", ())):
            self._body(part.body, inside)

    # --- definitions -----------------------------------------------------------------------------

    def _open(self, scope: _Open, statement: ast.stmt, place: _Place) -> int:
        index = len(self.scopes)
        self.scopes.append(scope)
        self._set(place, Assigned(scope.name, statement.lineno, Defined(index), place.sure))
        return index

    def _symbol(self, name: str, place: _Place) -> tuple[str | None, bool]:
        """The symbol the code of a definition belongs to, and whether it is the definition."""
        around = self.scopes[place.scope]
        if not place.direct or around.kind is ScopeKind.FUNCTION:
            return around.symbol, False
        return (f"{around.symbol}.{name}" if around.symbol else name), True

    def _function(self, node: FunctionNode, place: _Place) -> None:
        around = self.scopes[place.scope]
        words = {name.rpartition(".")[2] for d in node.decorator_list if (name := dotted_name(d))}
        parameters = _parameters(node.args)
        is_method = around.kind is ScopeKind.CLASS and "staticmethod" not in words
        for decorator in node.decorator_list:
            self._expression(decorator, place, node.name)
        symbol, _ = self._symbol(node.name, place)
        scope = _Open(
            ScopeKind.FUNCTION,
            node.name,
            place.scope,
            symbol,
            parameters,
            this=parameters[0].name if is_method and parameters else None,
            is_property=bool(words & _PROPERTIES),
        )
        index = self._open(scope, node, place)
        self._body(node.body, _Place(index, direct=False))

    def _class(self, node: ast.ClassDef, place: _Place) -> None:
        symbol, is_symbol = self._symbol(node.name, place)
        bases = tuple(expression(base) for base in node.bases)
        scope = _Open(ScopeKind.CLASS, node.name, place.scope, symbol, bases=bases)
        index = self._open(scope, node, place)
        self._body(node.body, _Place(index, direct=is_symbol))

    # --- names -----------------------------------------------------------------------------------

    def _set(self, place: _Place, assigned: Assigned) -> None:
        self.scopes[place.scope].assigned.append(assigned)

    def _assign(
        self, target: ast.expr, value: ast.expr | None, statement: ast.stmt, place: _Place
    ) -> None:
        line = statement.end_lineno or statement.lineno
        sure, in_loop = place.sure, bool(place.loops)
        if isinstance(target, ast.Name):
            self._set(place, Assigned(target.id, line, expression(value), sure, in_loop))
        elif isinstance(target, ast.Tuple | ast.List):
            parts = value.elts if isinstance(value, ast.Tuple | ast.List) else []
            if len(parts) != len(target.elts):
                parts = [None] * len(target.elts)
            for inner, part in zip(target.elts, parts, strict=True):
                self._assign(inner, part, statement, place)
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            method = self.scopes[place.scope]
            if method.this == target.value.id and method.outer is not None:
                held = Within(place.scope, expression(value))
                attribute = Assigned(target.attr, line, held, sure, in_loop)
                self.scopes[method.outer].attributes.append(attribute)

    # --- calls -----------------------------------------------------------------------------------

    def _sites(self, statement: ast.stmt, place: _Place) -> None:
        """The wanted calls in a statement, without those in the statements inside it."""
        if self._wanted is None and self._seen is None:
            return
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
            return  # a docstring
        for child in ast.iter_child_nodes(statement):
            if isinstance(child, ast.expr):
                self._expression(child, place)
            elif isinstance(child, ast.withitem):
                self._expression(child.context_expr, place)

    def _expression(self, node: ast.expr, place: _Place, decorates: str | None = None) -> None:
        if self._seen is not None:
            self._seen(node, place.scope, place.loops)
        if self._wanted is None:
            return
        calls = [inner for inner in ast.walk(node) if isinstance(inner, ast.Call)]
        for call in sorted(calls, key=lambda inner: (inner.lineno, inner.col_offset)):
            above = decorates if call is node else None
            if not self._wanted(call, above is not None):
                continue
            record = expression(call)
            assert isinstance(record, Call)
            end = call.end_lineno or call.lineno
            self.sites.append(Site(place.scope, place.loops, record, call.lineno, end, above))


def pattern(target: ast.expr) -> Pattern:
    """The names a loop gives a value."""
    if isinstance(target, ast.Tuple | ast.List):
        return tuple(map(pattern, target.elts))
    return target.id if isinstance(target, ast.Name) else ""


def _parameters(arguments: ast.arguments) -> tuple[Parameter, ...]:
    """The parameters of a function without `*args` and `**kwargs`."""

    def made(argument: ast.arg, default: ast.expr | None, by_name: bool = False) -> Parameter:
        annotation = dotted_name(argument.annotation) if argument.annotation else None
        value = expression(default) if default is not None else None
        return Parameter(argument.arg, annotation, value, by_name)

    by_place = [*arguments.posonlyargs, *arguments.args]
    missing: list[ast.expr | None] = [None] * (len(by_place) - len(arguments.defaults))
    found = [made(a, d) for a, d in zip(by_place, [*missing, *arguments.defaults], strict=True)]
    named = zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
    return (*found, *(made(argument, default, True) for argument, default in named))
