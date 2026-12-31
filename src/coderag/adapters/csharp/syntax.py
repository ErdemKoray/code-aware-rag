"""From the syntax tree of a C# file to the records of `csharp.model` (S29)."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from tree_sitter import Node

from coderag.adapters.basic.adapter import BasicFile, written
from coderag.adapters.basic.chunks import text_of
from coderag.adapters.csharp.model import (
    ARRAY,
    CONSTRUCTOR,
    TUPLE,
    Argument,
    Attribute,
    Await,
    Call,
    Cast,
    Choice,
    CSharpNotes,
    Expr,
    Item,
    Items,
    Join,
    Lambda,
    LocalFunction,
    Member,
    MethodNote,
    Name,
    New,
    Other,
    Param,
    Query,
    Returned,
    Scope,
    Site,
    Text,
    This,
    TypeNote,
    TypeOf,
    TypeRef,
    Use,
    Using,
    Value,
)
from coderag.adapters.records import Symbol, SymbolKind, symbol_id
from coderag.parsing.python import line_range

_TYPES = {
    "class_declaration": "class",
    "record_declaration": "class",
    "struct_declaration": "struct",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
}
_METHODS = frozenset(
    "method_declaration constructor_declaration local_function_statement "
    "destructor_declaration operator_declaration conversion_operator_declaration".split()
)
_BLOCKS = frozenset(
    "block for_statement using_statement switch_section catch_clause fixed_statement".split()
)
_LAMBDAS = frozenset({"lambda_expression", "anonymous_method_expression"})
_STRINGS = frozenset({"string_literal", "verbatim_string_literal", "raw_string_literal"})
_NAMES = frozenset({"identifier", "generic_name", "predefined_type"})
_CONTENT = frozenset({"string_literal_content", "raw_string_content", "escape_sequence"})
# What stands between a value and what is done with it without changing it.
_WRAPPERS = frozenset(
    {"parenthesized_expression", "postfix_unary_expression", "checked_expression", "ref_expression"}
)
# What is no value: types, names that are declared, and what is read where it is declared.
_SKIPPED_FIELDS = frozenset(
    "type returns name type_parameters parameters alias rank pattern_type operator".split()
)
_SKIPPED = frozenset(
    "attribute_list base_list type_parameter_list type_parameter_constraints_clause modifier "
    "parameter_list bracketed_parameter_list explicit_interface_specifier "
    "comment goto_statement".split()
)
_MAX_DEPTH = 120  # of an expression; one of an ordinary program has fewer than 40
_MAX_AFTER = 40
_MAX_TEXT = 120  # as the basic reader cuts what is called


def _named(node: Node) -> Iterator[Node]:
    return (child for child in node.named_children if child.type != "comment")


def _first(node: Node | None) -> Node | None:
    return next(_named(node), None) if node is not None else None


def _has(node: Node, token: str) -> bool:
    return any(child.type == token for child in node.children)


def _modifiers(node: Node) -> tuple[str, ...]:
    return tuple(text_of(child) for child in node.children if child.type == "modifier")


def type_of(node: Node | None, depth: int = 0) -> TypeRef | None:
    """A type as written; None for `var` and for what is no type."""
    if node is None or node.type == "implicit_type" or depth > _MAX_DEPTH:
        return None
    inner = node.child_by_field_name("type")
    match node.type:
        case "identifier" | "predefined_type":
            return TypeRef(text_of(node))
        case "nullable_type" | "ref_type" | "scoped_type" | "pointer_type":
            return type_of(inner or _first(node), depth + 1)
        case "generic_name":
            name, arguments = _first(node), node.named_children[-1]
            given = [type_of(child, depth + 1) or TypeRef("?") for child in _named(arguments)]
            if not given:  # typeof(IRepository<,>)
                given = [TypeRef("")] * (1 + sum(c.type == "," for c in arguments.children))
            return TypeRef(text_of(name) if name is not None else "?", tuple(given))
        case "qualified_name" | "alias_qualified_name":
            name = type_of(node.child_by_field_name("name"), depth + 1)
            before = node.child_by_field_name("qualifier")
            if name is None:
                return None
            if before is None:  # global::Shop.User
                return name
            of = type_of(before, depth + 1)
            return replace(name, name=f"{of.name}.{name.name}") if of is not None else name
        case "array_type":
            of = type_of(inner, depth + 1)
            return TypeRef(ARRAY, (of or TypeRef("?"),))
        case "tuple_type":
            parts = [type_of(c.child_by_field_name("type"), depth + 1) for c in _named(node)]
            return TypeRef(TUPLE, tuple(part or TypeRef("?") for part in parts))
        case "primary_constructor_base_type":
            return type_of(inner or _first(node), depth + 1)
        case "member_access_expression":  # what a pattern or `as` writes like a value
            return TypeRef(written(node)) if written(node) else None
    return None


def string_of(node: Node) -> str:
    return "".join(text_of(child) for child in node.children if child.type in _CONTENT)


@dataclass(slots=True)
class _Scope:
    parent: int | None
    method: int | None = None
    type: int | None = None
    is_lambda: bool = False
    values: dict[str, Value | LocalFunction] = field(default_factory=dict)
    returns: list[Returned] = field(default_factory=list)
    given_to: tuple[Call, int, int] | None = None


@dataclass(frozen=True, slots=True)
class _Place:
    """What is known of a node before it is looked at."""

    scope: int
    namespace: str = ""
    binding: Expr | None = None  # what stands before the `?` of `?.name`
    after: tuple[str, ...] = ()
    assigned: Expr | None = None
    kept: bool = False
    returns: int | None = None  # the scope of the lambda, or -1 - the method, it returns from

    def inner(self, **changes: Any) -> "_Place":
        """The place of something inside that is a value of its own."""
        return replace(self, **{"after": (), "assigned": None, "kept": False, **changes})


class CSharpFile:
    """A parsed file as its adapter sees it."""

    def __init__(self, path: str, basic: BasicFile) -> None:
        self.path = path
        self._basic = basic.reading
        self._own = {
            definition.node.id: symbol
            for definition, symbol in zip(basic.definitions, basic.reading.symbols[1:], strict=True)
        }
        first = basic.reading.symbols[0]
        self._owner_of_line = [first] * (first.end_line + 2)
        for symbol in basic.reading.symbols[1:]:
            for line in range(symbol.start_line, symbol.end_line + 1):
                self._owner_of_line[line] = symbol
        self._more: list[Symbol] = []  # methods without a body
        self._count: dict[str, int] = defaultdict(int)
        for symbol in basic.reading.symbols:
            self._count[symbol.qualname] += 1

        self._usings: list[Using] = []
        self._namespaces: dict[str, None] = {}
        self._types: list[TypeNote] = []
        self._members: list[dict[str, Value]] = []
        self._methods: list[MethodNote] = []
        self._returns: list[list[Returned]] = []
        self._scopes: list[_Scope] = [_Scope(None)]
        self._sites: list[Site] = []
        self._uses: list[Use] = []
        self._calls: dict[tuple[str, str], list[int]] = defaultdict(list)
        self._opened: dict[int, int] = {}  # node of a lambda or a query -> its scope
        self._read: dict[int, Expr] = {}
        self._walk(basic.root)
        self.notes = self._notes()

    @property
    def symbols(self) -> tuple[Symbol, ...]:
        return (*self._basic.symbols, *self._more)

    def owner(self, line: int) -> Symbol:
        return self._owner_of_line[line]

    def _notes(self) -> CSharpNotes:
        return CSharpNotes(
            usings=tuple(self._usings),
            namespaces=tuple(self._namespaces),
            types=tuple(
                replace(note, members=members)
                for note, members in zip(self._types, self._members, strict=True)
            ),
            methods=tuple(
                replace(note, returns=tuple(returns))
                for note, returns in zip(self._methods, self._returns, strict=True)
            ),
            scopes=tuple(
                Scope(
                    parent=scope.parent,
                    method=scope.method,
                    type=scope.type,
                    is_lambda=scope.is_lambda,
                    values=scope.values,
                    returns=tuple(scope.returns),
                    given_to=scope.given_to,
                )
                for scope in self._scopes
            ),
            sites=tuple(self._sites),
            uses=tuple(self._uses),
            calls={key: tuple(found) for key, found in self._calls.items()},
        )

    # --- the walk --------------------------------------------------------------------------------

    def _walk(self, root: Node) -> None:
        # Not recursive, so a deep tree does no harm.
        self._waiting: list[tuple[Node, _Place]] = [(root, _Place(0, returns=None))]
        while self._waiting:
            node, place = self._waiting.pop()
            before = len(self._waiting)
            self._look(node, place)
            self._waiting[before:] = reversed(self._waiting[before:])

    def _go(self, node: Node | None, place: _Place) -> None:
        if node is not None:
            self._waiting.append((node, place))

    def _inside(self, node: Node, place: _Place) -> None:
        """Everything in a node that can hold a value."""
        inner = place.inner()
        for index, child in enumerate(node.children):
            if not child.is_named or child.type in _SKIPPED:
                continue
            if node.field_name_for_child(index) in _SKIPPED_FIELDS:
                continue
            self._go(child, inner)

    def _look(self, node: Node, place: _Place) -> None:
        kind = node.type
        if kind in _TYPES:
            self._type(node, place)
        elif kind in _METHODS:
            self._method(node, place)
        elif kind in _LAMBDAS:
            self._lambda(node, place)
        elif kind in ("namespace_declaration", "file_scoped_namespace_declaration"):
            self._namespace(node, place)
        elif kind == "using_directive":
            self._using(node)
        elif kind in ("property_declaration", "indexer_declaration"):
            self._property(node, place)
        elif kind in ("field_declaration", "event_field_declaration"):
            self._field(node, place)
        elif kind == "variable_declaration":
            self._variables(node, place)
        elif kind in ("foreach_statement",):
            self._foreach(node, place)
        elif kind in _BLOCKS:
            self._inside(node, replace(place, scope=self._open(place.scope)))
        elif kind == "query_expression":
            self._query(node, place)
        elif kind == "return_statement":
            self._return(_first(node), place)
        elif kind == "arrow_expression_clause":
            self._return(_first(node), place)
        elif kind in ("invocation_expression", "object_creation_expression"):
            self._call(node, place)
        elif kind == "member_access_expression":
            self._member(node, place)
        elif kind == "member_binding_expression":
            self._use(node, node.child_by_field_name("name"), place)
        elif kind in ("identifier", "generic_name"):
            self._use(node, node, place)
        elif kind == "conditional_access_expression":
            self._conditional(node, place)
        elif kind == "assignment_expression":
            self._assignment(node, place)
        elif kind in _WRAPPERS or kind == "await_expression":
            self._go(_first(node), place)
        elif kind == "element_access_expression":
            self._go(
                node.child_by_field_name("expression"),
                replace(place, after=("[]", *place.after)[:_MAX_AFTER], kept=False),
            )
            self._go(node.child_by_field_name("subscript"), place.inner())
        elif kind in ("declaration_expression", "declaration_pattern", "recursive_pattern"):
            self._declared(node, place)
            self._inside(node, place)
        elif kind in ("catch_declaration", "var_pattern", "parenthesized_variable_designation"):
            self._declared(node, place)
        elif kind in ("as_expression", "is_expression"):
            self._go(node.child_by_field_name("left"), place.inner())
        else:
            self._inside(node, place)

    def _open(self, parent: int, **said: Any) -> int:
        self._scopes.append(_Scope(parent, **said))
        return len(self._scopes) - 1

    def _hold(self, scope: int, name: str, value: Value | LocalFunction) -> None:
        self._scopes[scope].values.setdefault(name, value)

    # --- definitions -----------------------------------------------------------------------------

    def _namespace(self, node: Node, place: _Place) -> None:
        name = node.child_by_field_name("name")
        whole = ".".join(part for part in (place.namespace, written(name) if name else "") if part)
        self._namespaces.setdefault(whole)
        self._inside(node, replace(place, namespace=whole))

    def _using(self, node: Node) -> None:
        alias = node.child_by_field_name("name")
        named = [c for c in _named(node) if alias is None or c.id != alias.id]
        target = type_of(named[-1]) if named else None
        if target is None:
            return
        self._usings.append(
            Using(
                target.name,
                alias=text_of(alias) if alias is not None else None,
                type=target if alias is not None else None,
                static=_has(node, "static"),
                everywhere=_has(node, "global"),
            )
        )

    def _type_of_scope(self, scope: int | None) -> int | None:
        while scope is not None:
            if self._scopes[scope].type is not None:
                return self._scopes[scope].type
            scope = self._scopes[scope].parent
        return None

    def _type(self, node: Node, place: _Place) -> None:
        name = node.child_by_field_name("name")
        if name is None:
            return
        lists = {child.type: child for child in node.named_children}
        index = len(self._types)
        scope = self._open(place.scope, type=index)
        symbol = self._own.get(node.id)
        generics = lists.get("type_parameter_list")
        members: dict[str, Value] = {}
        self._members.append(members)
        bases = lists.get("base_list")
        written_bases = [b for b in _named(bases) if b.type != "argument_list"] if bases else []
        primary = self._params(lists.get("parameter_list"))
        self._types.append(
            TypeNote(
                name=text_of(name),
                symbol=(symbol or self.owner(line_range(node)[0])).id,
                own=symbol is not None,
                scope=scope,
                kind=_TYPES[node.type],
                namespace=place.namespace,
                outer=self._type_of_scope(place.scope),
                generics=_generics(generics),
                constraints=_constraints(node),
                bases=tuple(type_of(base) or TypeRef("?") for base in written_bases),
                modifiers=_modifiers(node),
                attributes=self._attributes(node, scope),
                primary=primary,
                record=node.type == "record_declaration",
            )
        )
        for param in primary:
            members[param.name] = Value(param.type)
        inner = place.inner(scope=scope, returns=None)
        for base in written_bases:
            for child in _named(base):
                if child.type == "argument_list":
                    self._go(child, inner)
        for child in _named(bases) if bases is not None else ():
            if child.type == "argument_list":
                self._go(child, inner)
        body = node.child_by_field_name("body")
        if node.type == "enum_declaration":
            for child in _named(body) if body is not None else ():
                if (entry := child.child_by_field_name("name")) is not None:
                    members[text_of(entry)] = Value(TypeRef(text_of(name)), static=True)
        elif body is not None:
            self._inside(body, inner)

    def _params(self, node: Node | None) -> tuple[Param, ...]:
        if node is None:
            return ()
        if node.type == "implicit_parameter":
            return (Param(text_of(node), None),)
        found: list[Param] = []
        loose: TypeRef | None = None  # `params T[] rest` is not in a node of its own
        for index, child in enumerate(node.children):
            role = node.field_name_for_child(index)
            if child.type == "parameter":
                name = child.child_by_field_name("name")
                if name is None:
                    continue
                said = _modifiers(child)
                value = child.named_children[-1]
                has_default = value.id != name.id
                marks = [a for a in child.named_children if a.type == "attribute_list"]
                found.append(
                    Param(
                        text_of(name),
                        type_of(child.child_by_field_name("type")),
                        optional=has_default,
                        many="params" in said,
                        this="this" in said,
                        default=self._expr(value, 0, None) if has_default else None,
                        attributes=tuple(
                            _attribute_name(mark)
                            for held in marks
                            for mark in _named(held)
                            if mark.type == "attribute"
                        ),
                    )
                )
            elif role == "type":
                loose = type_of(child)
            elif role == "name":
                found.append(Param(text_of(child), loose, optional=True, many=True))
        return tuple(found)

    def _attributes(self, node: Node, scope: int) -> tuple[Attribute, ...]:
        found = []
        for held in node.named_children:
            if held.type != "attribute_list":
                continue
            for mark in _named(held):
                if mark.type != "attribute":
                    continue
                given = next(
                    (c for c in mark.named_children if c.type == "attribute_argument_list"), None
                )
                arguments = self._arguments(given, scope, None, 0)
                found.append(Attribute(_attribute_name(mark), arguments, *line_range(mark)))
        return tuple(found)

    def _method(self, node: Node, place: _Place) -> None:
        name = node.child_by_field_name("name")
        index = len(self._methods)
        local = node.type == "local_function_statement"
        scope = self._open(place.scope, method=index)
        around = self._type_of_scope(place.scope)
        first, last = line_range(node)
        body = node.child_by_field_name("body")
        is_constructor = node.type == "constructor_declaration"
        called = text_of(name) if name is not None else "operator"
        if node.type == "destructor_declaration":
            called = f"~{called}"
        symbol = self._own.get(node.id)
        if symbol is None and body is None and around is not None and name is not None:
            symbol = self._without_body(node, around, called, first, last)
        params = self._params(node.child_by_field_name("parameters"))
        self._methods.append(
            MethodNote(
                name=CONSTRUCTOR if is_constructor else called,
                symbol=(symbol or self.owner(first)).id,
                own=symbol is not None,
                type=around,
                params=params,
                generics=_generics(node.child_by_field_name("type_parameters")),
                constraints=_constraints(node),
                returned=type_of(
                    node.child_by_field_name("returns") or node.child_by_field_name("type")
                ),
                modifiers=_modifiers(node),
                attributes=self._attributes(node, scope),
                scope=scope,
                first_line=first,
                name_line=line_range(name)[0] if name is not None else first,
                local=local,
                has_body=body is not None,
            )
        )
        self._returns.append([])
        if local:
            self._hold(place.scope, called, LocalFunction(index))
        for param in params:
            self._hold(scope, param.name, Value(param.type))
        inner = place.inner(scope=scope, returns=-1 - index)
        for child in node.named_children:
            if child.type == "constructor_initializer":
                self._inside(child, inner)
        self._go(body, inner)

    def _without_body(
        self, node: Node, around: int, called: str, first: int, last: int
    ) -> Symbol | None:
        """The symbol of a method of an interface, or an abstract one: it stands in the chunk of
        its type."""
        of = self._types[around]
        holder = next((c for c in self._basic.chunks if c.start_line <= first <= c.end_line), None)
        if not of.own or holder is None or not self._within(of.symbol, first, last):
            return None
        qualname = f"{of.symbol.partition('::')[2].partition('#')[0]}.{called}"
        self._count[qualname] += 1
        made = Symbol(
            id=symbol_id(self.path, qualname, self._count[qualname]),
            path=self.path,
            qualname=qualname,
            kind=SymbolKind.METHOD,
            start_line=first,
            end_line=last,
            signature=" ".join(text_of(node).rstrip("; \r\n").split())[:1_000],
            held_in=holder.id,
        )
        self._more.append(made)
        return made

    def _within(self, symbol: str, first: int, last: int) -> bool:
        return all(self.owner(line).id == symbol for line in (first, last))

    # --- values that have a name -----------------------------------------------------------------

    def _property(self, node: Node, place: _Place) -> None:
        name = node.child_by_field_name("name")
        around = self._type_of_scope(place.scope)
        said = _modifiers(node)
        value, scope = node.child_by_field_name("value"), None
        if value is not None and value.type == "arrow_expression_clause":
            value = _first(value)
        elif value is None:
            value, scope = self._getter(node, place)
        inner = place.inner(returns=None)
        if value is not None and scope is None:
            self._go(value, replace(inner, kept=True))
        else:
            self._go(node.child_by_field_name("accessors"), inner)
        accessors = node.child_by_field_name("accessors")
        if value is not None and scope is None and accessors is not None:
            self._go(accessors, inner)
        if around is None or name is None:
            return
        self._members[around][text_of(name)] = Value(
            type_of(node.child_by_field_name("type")),
            self._expr(value, scope if scope is not None else place.scope, None)
            if value is not None
            else None,
            fixed="static" in said and not _has_setter(node),
            static="static" in said,
            scope=scope,
            line=line_range(name)[0],
        )

    def _getter(self, node: Node, place: _Place) -> tuple[Node | None, int | None]:
        """What `get { return x; }` returns, when that is all it does."""
        held = node.child_by_field_name("accessors")
        for accessor in _named(held) if held is not None else ():
            body = accessor.child_by_field_name("body")
            if not _has(accessor, "get") or body is None:
                continue
            only = [child for child in _named(body)]
            if body.type == "arrow_expression_clause" and only:
                return only[0], place.scope
            if len(only) == 1 and only[0].type == "return_statement":
                return _first(only[0]), place.scope
        return None, None

    def _field(self, node: Node, place: _Place) -> None:
        around = self._type_of_scope(place.scope)
        said = _modifiers(node)
        for held in _named(node):
            if held.type != "variable_declaration":
                continue
            of = type_of(held.child_by_field_name("type"))
            for name, value in _declarators(held):
                self._go(value, place.inner(returns=None, kept=True))
                if around is not None:
                    self._members[around][text_of(name)] = Value(
                        of,
                        self._expr(value, place.scope, None) if value is not None else None,
                        fixed="const" in said or {"static", "readonly"} <= set(said),
                        static="const" in said or "static" in said,
                        line=line_range(name)[0],
                    )

    def _variables(self, node: Node, place: _Place) -> None:
        of = type_of(node.child_by_field_name("type"))
        for name, value in _declarators(node):
            self._go(value, place.inner())
            made = self._expr(value, place.scope, place.binding) if value is not None else None
            self._hold(place.scope, text_of(name), Value(of, made))

    def _declared(self, node: Node, place: _Place) -> None:
        """The names of `out var x`, `is User u`, `var (a, b)`."""
        of = type_of(node.child_by_field_name("type"))
        for child in node.children_by_field_name("name"):
            if child.type == "identifier":
                self._hold(place.scope, text_of(child), Value(of))

    def _foreach(self, node: Node, place: _Place) -> None:
        scope = self._open(place.scope)
        inner = place.inner(scope=scope)
        name, over = node.child_by_field_name("left"), node.child_by_field_name("right")
        self._go(over, inner)
        if name is not None and name.type == "identifier":
            made = self._expr(over, scope, place.binding) if over is not None else None
            of = type_of(node.child_by_field_name("type"))
            self._hold(scope, text_of(name), Value(of, made, each=True))
        else:
            self._go(name, inner)
        self._go(node.child_by_field_name("body"), inner)

    def _opens(self, node: Node, parent: int) -> int:
        """The scope of a lambda or a query, made when the first asks for it."""
        if node.id not in self._opened:
            self._opened[node.id] = self._open(parent, is_lambda=node.type in _LAMBDAS)
        return self._opened[node.id]

    def _lambda(self, node: Node, place: _Place) -> None:
        scope = self._opens(node, place.scope)
        for position, param in enumerate(self._params(node.child_by_field_name("parameters"))):
            value = Value(param.type, place=position if param.type is None else None)
            self._hold(scope, param.name, value)
        body = node.child_by_field_name("body") or next(
            (child for child in _named(node) if child.type == "block"), None
        )
        inner = place.inner(scope=scope, returns=scope)
        if body is not None and body.type != "block":
            self._return(body, inner)
        else:
            self._go(body, inner)

    def _return(self, value: Node | None, place: _Place) -> None:
        if value is None:
            return
        self._go(value, place.inner())
        if place.returns is None:
            return
        returned = (place.scope, self._expr(value, place.scope, place.binding))
        if place.returns < 0:
            self._returns[-1 - place.returns].append(returned)
        else:
            self._scopes[place.returns].returns.append(returned)

    def _query(self, node: Node, place: _Place) -> None:
        scope = self._opens(node, place.scope)
        inner = place.inner(scope=scope)
        for clause in _named(node):
            name = clause.child_by_field_name("name")
            values = [c for c in _named(clause) if name is None or c.id != name.id]
            if name is not None and values and clause.type != "join_into_clause":
                over = values[-1] if clause.type == "from_clause" else values[0]
                if clause.type == "join_clause" and values[0].type not in _NAMES | {
                    "member_access_expression",
                    "invocation_expression",
                }:
                    over = values[-1]
                made = self._expr(over, scope, place.binding)
                each = clause.type != "let_clause"
                self._hold(scope, text_of(name), Value(None, made, each=each))
            elif clause.type in ("identifier", "join_into_clause"):  # `into g`
                self._hold(scope, text_of(name or clause), Value())
                continue
            self._inside(clause, inner)

    # --- places ----------------------------------------------------------------------------------

    def _call(self, node: Node, place: _Place) -> None:
        made = self._expr(node, place.scope, place.binding)
        held = node.child_by_field_name("arguments")
        self._go(node.child_by_field_name("initializer"), place.inner())
        if not isinstance(made, Call | New):
            self._inside(node, place)
            return
        if isinstance(made, Call):
            function = node.child_by_field_name("function")
            assert function is not None
            name = function.child_by_field_name("name") or function
            if text_of(function) == "nameof":
                return
            of = function.child_by_field_name("expression")
            if function.type == "member_access_expression":
                after = (made.name, *place.after)[:_MAX_AFTER]
                self._go(of, replace(place, after=after, kept=False))
            elif function.type not in _NAMES and function.type != "member_binding_expression":
                self._go(function, place.inner())
            for position, argument in enumerate(held.named_children if held is not None else ()):
                value = argument.named_children[-1] if argument.named_children else None
                if value is not None and value.type in _LAMBDAS:
                    scope = self._opens(value, place.scope)
                    self._scopes[scope].given_to = (made, place.scope, position)
        else:
            function = name = node.child_by_field_name("type") or node
        line = line_range(name)[0]
        # The owner of a reference is found as the basic reader finds it.
        owner = self.owner(line_range(function)[0]).id
        text = written(function)
        if len(text) > _MAX_TEXT:
            text = f"(...).{text.rsplit('.', 1)[-1]}"[:_MAX_TEXT]
        self._calls[owner, text].append(len(self._sites))
        self._sites.append(
            Site(
                scope=place.scope,
                expr=made,
                begin=line_range(node)[0],
                first_line=line,
                last_line=line_range(node)[1],
                owner=self.owner(line).id,
                text=text,
                after=place.after,
                assigned=place.assigned,
                kept=place.kept,
            )
        )
        if held is not None:
            self._inside(held, place)

    def _member(self, node: Node, place: _Place) -> None:
        name = node.child_by_field_name("name")
        self._use(node, name, place)
        after = ((text_of(name),) if name is not None else ()) + place.after
        of = node.child_by_field_name("expression")
        self._go(of, replace(place, after=after[:_MAX_AFTER], kept=False))

    def _use(self, node: Node, name: Node | None, place: _Place) -> None:
        made = self._expr(node, place.scope, place.binding)
        if name is None or not isinstance(made, Name | Member):
            return
        line = line_range(name)[0]
        self._uses.append(
            Use(
                scope=place.scope,
                expr=made,
                begin=line_range(node)[0],
                line=line,
                owner=self.owner(line).id,
                after=place.after,
                kept=place.kept,
                target=place.assigned is not None and not place.after,
            )
        )

    def _conditional(self, node: Node, place: _Place) -> None:
        condition = node.child_by_field_name("condition")
        others = [c for c in _named(node) if condition is None or c.id != condition.id]
        if condition is None or not others:
            self._inside(node, place)
            return
        after = _bound(others[-1])
        self._go(condition, replace(place, after=(*after, *place.after)[:_MAX_AFTER], kept=False))
        base = self._expr(condition, place.scope, place.binding)
        self._go(others[-1], replace(place, binding=base, kept=False))

    def _assignment(self, node: Node, place: _Place) -> None:
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        value = self._expr(right, place.scope, place.binding) if right is not None else None
        target = self._expr(left, place.scope, place.binding) if left is not None else None
        kept = isinstance(target, Name | Member) and not (
            isinstance(target, Name) and self._is_local(target.name, place.scope)
        )
        self._go(left, replace(place.inner(), assigned=value))
        self._go(right, replace(place.inner(), kept=kept))

    def _is_local(self, name: str, scope: int | None) -> bool:
        while scope is not None and self._scopes[scope].type is None:
            if name in self._scopes[scope].values:
                return True
            scope = self._scopes[scope].parent
        return False

    # --- expressions -----------------------------------------------------------------------------

    def _expr(self, node: Node, scope: int, binding: Expr | None, depth: int = 0) -> Expr:
        found = self._read.get(node.id)
        if found is None:
            if depth > _MAX_DEPTH:
                return Other()  # not kept: what lies deeper is read when it is its turn
            found = self._read[node.id] = self._made(node, scope, binding, depth + 1)
        return found

    def _arguments(
        self, node: Node | None, scope: int, binding: Expr | None, depth: int
    ) -> tuple[Argument, ...]:
        found = []
        for child in _named(node) if node is not None else ():
            if child.type not in ("argument", "attribute_argument"):
                continue
            name = child.child_by_field_name("name")
            value = child.named_children[-1] if child.named_children else None
            made: Expr = This()  # `this` is no node of its own
            if value is not None and (name is None or value.id != name.id):
                made = self._expr(value, scope, binding, depth)
            found.append(Argument(made, text_of(name) if name is not None else None))
        return tuple(found)

    def _made(self, node: Node, scope: int, binding: Expr | None, depth: int) -> Expr:
        def of(child: Node | None) -> Expr:
            return self._expr(child, scope, binding, depth) if child is not None else Other()

        def named(child: Node | None) -> Name:
            written_type = type_of(child)
            if written_type is None:
                return Name(text_of(child) if child is not None else "?")
            return Name(written_type.name, written_type.args)

        kind = node.type
        fields = node.child_by_field_name
        if kind in _NAMES:
            return named(node)
        if kind == "alias_qualified_name":
            return named(fields("name"))
        if kind in _STRINGS:
            return Text(string_of(node))
        if kind == "interpolated_string_expression":
            parts: list[Expr] = []
            for child in node.named_children:
                if child.type == "string_content":
                    said = text_of(child).replace("{{", "{").replace("}}", "}")
                    if parts and isinstance(parts[-1], Text):
                        said = parts.pop().value + said
                    parts.append(Text(said))
                elif child.type == "interpolation":
                    held = [c for c in _named(child) if c.type != "interpolation_brace"]
                    parts.append(of(held[0] if held else None))
            return Join(tuple(parts))
        if kind == "member_access_expression":
            before = fields("expression")
            base = of(before) if before is not None else This(_has(node, "base"))
            name = named(fields("name"))
            return Member(base, name.name, name.args)
        if kind == "member_binding_expression":
            name = named(fields("name"))
            return Member(binding or Other(), name.name, name.args)
        if kind == "conditional_access_expression":
            condition = fields("condition")
            others = [c for c in _named(node) if condition is None or c.id != condition.id]
            if condition is None or not others:
                return Other()
            return self._expr(others[-1], scope, of(condition), depth)
        if kind == "invocation_expression":
            arguments = self._arguments(fields("arguments"), scope, binding, depth)
            return Call(of(fields("function")), arguments)
        if kind == "object_creation_expression":
            arguments = self._arguments(fields("arguments"), scope, binding, depth)
            return New(type_of(fields("type")), arguments)
        if kind == "implicit_object_creation_expression":
            return New(None, self._arguments(_first(node), scope, binding, depth))
        if kind == "cast_expression":
            target = type_of(fields("type"))
            return Cast(target, of(fields("value"))) if target else of(fields("value"))
        if kind == "as_expression":
            target = type_of(fields("right"))
            return Cast(target, of(fields("left"))) if target else of(fields("left"))
        if kind == "await_expression":
            return Await(of(_first(node)))
        if kind in _WRAPPERS:
            inner = _first(node)
            return of(inner) if inner is not None else This()
        if kind == "typeof_expression":
            target = type_of(fields("type"))
            return TypeOf(target) if target else Other()
        if kind in _LAMBDAS:
            return Lambda(self._opens(node, scope))
        if kind == "query_expression":
            inside = self._opens(node, scope)
            clause = next((c for c in _named(node) if c.type == "select_clause"), None)
            selected = _first(clause)
            if selected is None:
                return Query(inside, Other())
            return Query(inside, self._expr(selected, inside, binding, depth))
        if kind == "binary_expression":
            left, right = fields("left"), fields("right")
            if _has(node, "+"):
                return Join((of(left), of(right)))
            if _has(node, "??"):
                return Choice((of(left), of(right)))
            return Other(text_of(node)[:_MAX_TEXT])
        if kind == "conditional_expression":
            return Choice((of(fields("consequence")), of(fields("alternative"))))
        if kind == "switch_expression":
            arms = [c for c in _named(node) if c.type == "switch_expression_arm"]
            return Choice(tuple(of(arm.named_children[-1]) for arm in arms if arm.named_children))
        if kind == "assignment_expression":
            return of(fields("right"))
        if kind == "element_access_expression":
            before = fields("expression")
            return Item(of(before) if before is not None else This())
        if kind == "element_binding_expression":
            return Item(binding or Other())
        if kind in ("collection_expression", "initializer_expression"):
            return Items(tuple(of(_unwrapped(c)) for c in _named(node)))
        if kind in ("array_creation_expression", "implicit_array_creation_expression"):
            held = next((c for c in _named(node) if c.type == "initializer_expression"), None)
            return of(held) if held is not None else Items(())
        if kind in ("this", "this_expression", "base", "base_expression"):
            return This(kind.startswith("base"))
        return Other(text_of(node)[:_MAX_TEXT])


def _unwrapped(node: Node) -> Node:
    while node.type in ("collection_element", "expression_element") and node.named_children:
        node = node.named_children[0]
    return node


def _bound(node: Node) -> tuple[str, ...]:
    """The names behind the `?` of `a?.B.C()`, the first one first."""
    names: list[str] = []
    for _ in range(_MAX_AFTER):
        name = node.child_by_field_name("name")
        inner = (
            node.child_by_field_name("function")
            or node.child_by_field_name("condition")
            or node.child_by_field_name("expression")
        )
        if name is not None and node.type in (
            "member_binding_expression",
            "member_access_expression",
        ):
            written_type = type_of(name)
            names.insert(0, written_type.name if written_type else text_of(name))
        if inner is None:
            break
        node = inner
    return tuple(names)


def _attribute_name(mark: Node) -> str:
    name = type_of(mark.child_by_field_name("name"))
    found = name.name.rpartition(".")[2] if name is not None else ""
    return found.removesuffix("Attribute") or found


def _generics(node: Node | None) -> tuple[str, ...]:
    if node is None:
        return ()
    names = (c.child_by_field_name("name") for c in node.named_children)
    return tuple(text_of(name) for name in names if name is not None)


def _constraints(node: Node) -> dict[str, tuple[TypeRef, ...]]:
    found = {}
    for clause in node.named_children:
        if clause.type != "type_parameter_constraints_clause" or not clause.named_children:
            continue
        given = (type_of(c.child_by_field_name("type")) for c in clause.named_children[1:])
        if types := tuple(one for one in given if one is not None):
            found[text_of(clause.named_children[0])] = types
    return found


def _declarators(node: Node) -> Iterator[tuple[Node, Node | None]]:
    for child in _named(node):
        if child.type != "variable_declarator":
            continue
        name = child.child_by_field_name("name")
        if name is None:
            continue
        rest: Sequence[Node] = [
            c for c in _named(child) if c.id != name.id and c.type != "bracketed_argument_list"
        ]
        yield name, rest[-1] if rest else None


def _has_setter(node: Node) -> bool:
    held = node.child_by_field_name("accessors")
    return held is not None and any(_has(a, "set") for a in _named(held))
