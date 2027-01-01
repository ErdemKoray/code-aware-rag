"""Read a parsed file of TypeScript or JavaScript into the records of `expressions` (S28).

One query finds the nodes that matter, in source order. Which function a node stands in follows from
where the functions begin and end, so no tree is walked by hand. Names are found by function, not
by block: two variables of one name in two blocks of a function are read as one.
"""

import re
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import count

from tree_sitter import Language, Node, Query

from coderag.adapters.basic.adapter import BasicFile, written
from coderag.adapters.basic.chunks import Definition, simple_name, text_of
from coderag.adapters.records import (
    Extracted,
    Import,
    Ref,
    Reference,
    ReferenceKind,
    Symbol,
    SymbolKind,
    symbol_id,
)
from coderag.adapters.typescript.expressions import (
    NOTHING,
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
    Object,
    Other,
    Param,
    Same,
    Scope,
    ScriptNotes,
    Site,
    Text,
    Within,
    dotted,
    in_place_of,
    is_small,
)
from coderag.parsing.python import capture, line_range

FUNCTIONS = frozenset(
    "function_declaration generator_function_declaration method_definition arrow_function "
    "function_expression generator_function".split()
)
_CLASSES = frozenset({"class_declaration", "abstract_class_declaration", "class"})
_ELEMENTS = frozenset({"jsx_opening_element", "jsx_self_closing_element"})
_FIELDS = frozenset({"public_field_definition", "field_definition"})
WRAPPED = frozenset(  # an expression with something around it that does not change its value
    "parenthesized_expression as_expression satisfies_expression non_null_expression "
    "await_expression type_assertion instantiation_expression".split()
)
_WANTED = (
    FUNCTIONS
    | _CLASSES
    | _ELEMENTS
    | _FIELDS
    | frozenset(
        "variable_declarator assignment_expression augmented_assignment_expression "
        "update_expression "
        "return_statement if_statement for_in_statement catch_clause call_expression "
        "new_expression "
        "import_statement export_statement pair object shorthand_property_identifier "
        "jsx_expression".split()
    )
)
FETCH = "globalThis.fetch"
_TYPE_OF_FETCH = re.compile(r":\s*typeof\s+(?:(?:globalThis|window)\.)?fetch(?:\s*\|\s*undefined)?")
_MAX_DEPTH = 40  # of an expression
_MAX_TEXT = 500
_MAX_CALLEE = 120
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\n": ""}


@cache
def _nodes_query(language: Language) -> Query:
    known = [kind for kind in sorted(_WANTED) if language.id_for_node_kind(kind, True)]
    return Query(language, "\n".join(f"({kind}) @node" for kind in known))


@dataclass(slots=True)
class _Scope:
    parent: int | None
    node: Node
    symbol: str | None = None
    within: int | None = None
    values: dict[str, Expr] = field(default_factory=dict)
    late: dict[str, Expr] = field(default_factory=dict)  # given a value by an inner function
    changed: set[str] = field(default_factory=set)  # given another one there
    returns: list[tuple[tuple[Expr, ...], Expr]] = field(default_factory=list)


@dataclass(slots=True)
class _Class:
    node: Node
    scope: int
    symbol: str | None
    base: Expr | None = None
    constructor: int | None = None
    members: dict[str, Expr] = field(default_factory=dict)
    assigned: dict[str, Expr] = field(default_factory=dict)
    changed: set[str] = field(default_factory=set)  # by other methods than the constructor
    types: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Element:
    """A tag of JSX, for the extractors."""

    node: Node  # the opening or self-closing tag
    scope: int
    name: str


class ScriptFile:
    """What the extractors get: the tree, and what was read from it."""

    def __init__(self, source: bytes, path: str, language: Language, basic: BasicFile) -> None:
        self.source = source
        self.path = path
        self.language = language
        self.root = basic.root
        self._basic = basic
        self._scopes = [_Scope(None, basic.root)]
        self._scope_of: dict[int, int] = {}  # node of a function -> its scope
        self._classes: list[_Class] = []
        self._class_of: dict[int, int] = {}
        self.sites: list[Site] = []
        self.elements: list[Element] = []
        self.objects: list[Node] = []
        self.found_calls: list[tuple[str, Extracted]] | None = None  # shared by their extractors
        self.imports: list[Import] = []
        self.exports: dict[str, Expr] = {}
        self._stars: list[str] = []
        self._defaults: list[tuple[Expr, Expr]] = []
        self._used: list[tuple[int, ReferenceKind, str, str, int, Expr]] = []

        nodes = capture(_nodes_query(language), basic.root).get("node", ())
        self._nodes = sorted(nodes, key=lambda node: (node.start_byte, -node.end_byte))
        self.symbols = self._symbols()
        self._spans = self._symbol_spans()
        self._number()
        self._read()
        self.references, names = self._references()
        self.notes = ScriptNotes(
            scopes=tuple(self._scope_note(scope) for scope in self._scopes),
            classes=tuple(
                ClassNote(
                    symbol=c.symbol,
                    scope=c.scope,
                    base=c.base,
                    constructor=c.constructor,
                    members=_lasting(c.members, c.changed),
                    assigned=_lasting(c.assigned, c.changed),
                    types=c.types,
                )
                for c in self._classes
            ),
            sites=tuple(self.sites),
            exports=self.exports,
            stars=tuple(self._stars),
            names=names,
            defaults=tuple(self._defaults),
        )

    # --- symbols ---------------------------------------------------------------------------------

    def _symbols(self) -> tuple[Symbol, ...]:
        """The definitions of the basic reader, then the functions that have no chunk of their own:
        those of an object (`api.getUsers`) and those that are handed to a call at the top of the
        file (`const useStore = create(() => ...)`)."""
        basic = self._basic.reading
        seen: dict[str, int] = defaultdict(int)
        for symbol in basic.symbols:
            seen[symbol.qualname] += 1
        self._defined: dict[int, Symbol] = {
            definition.node.id: symbol
            for definition, symbol in zip(self._basic.definitions, basic.symbols[1:], strict=True)
        }
        held = []
        taken = {definition.outer.start_byte for definition in self._basic.definitions}
        for qualname, outer, node, kind in self._held():
            if node.id in self._defined or outer.start_byte in taken:
                continue
            seen[qualname] += 1
            first, last = line_range(outer)
            chunk = next((c for c in basic.chunks if c.start_line <= first <= c.end_line), None)
            symbol = Symbol(
                id=symbol_id(self.path, qualname, seen[qualname]),
                path=self.path,
                qualname=qualname,
                kind=kind,
                start_line=first,
                end_line=last,
                signature=self._signature(outer, node),
                held_in=chunk.id if chunk is not None else None,
            )
            self._defined[node.id] = symbol
            held.append((outer, symbol))
        self._held_spans = held
        return (*basic.symbols, *(symbol for _, symbol in held))

    def _held(self) -> list[tuple[str, Node, Node, SymbolKind]]:
        """(name, the node with its lines, the function or the call, kind)."""
        found: list[tuple[str, Node, Node, SymbolKind]] = []

        def look(name: str, outer: Node, value: Node | None, depth: int) -> None:
            value = bare(value)
            if value is None or depth > 6:
                return
            if value.type in FUNCTIONS and depth:
                found.append((name, outer, value, SymbolKind.METHOD))
            elif value.type == "object":
                for entry in value.named_children:
                    if entry.type == "pair":
                        key = key_of(entry.child_by_field_name("key"))
                        if key:
                            inner = f"{name}.{simple_name(key)}"
                            look(inner, entry, entry.child_by_field_name("value"), depth + 1)
                    elif entry.type == "method_definition":
                        key = key_of(entry.child_by_field_name("name"))
                        if key:
                            inner = f"{name}.{simple_name(key)}"
                            found.append((inner, entry, entry, SymbolKind.METHOD))
            elif value.type == "call_expression" and not depth:
                arguments = value.child_by_field_name("arguments")
                inside = arguments.named_children if arguments is not None else []
                if any(argument.type in FUNCTIONS for argument in inside):
                    found.append((name, outer, value, SymbolKind.FUNCTION))
                elif _is_client(value):
                    found.append((name, outer, value, SymbolKind.ALIAS))

        for statement in self.root.named_children:
            inner = statement
            if statement.type == "export_statement":
                value = statement.child_by_field_name("value")
                if value is not None:
                    look("default", statement, value, 0)
                    continue
                inner = statement.child_by_field_name("declaration") or statement
            if inner.type in ("lexical_declaration", "variable_declaration"):
                declared = [c for c in inner.named_children if c.type == "variable_declarator"]
                for one in declared:
                    name = one.child_by_field_name("name")
                    if name is not None and name.type == "identifier":
                        outer = statement if len(declared) == 1 else one
                        look(text_of(name), outer, one.child_by_field_name("value"), 0)
            elif inner.type == "expression_statement" and inner.named_children:
                assigned = inner.named_children[0]
                left = assigned.child_by_field_name("left")
                if assigned.type == "assignment_expression" and left is not None:
                    if text_of(left) == "module.exports":
                        look("default", statement, assigned.child_by_field_name("right"), 0)
        return found

    def _signature(self, outer: Node, node: Node) -> str | None:
        body = node.child_by_field_name("body")
        if body is None:
            return None
        text = self.source[outer.start_byte : body.start_byte].decode("utf-8", errors="replace")
        return re.sub(r"\s*=>$", "", " ".join(text.split()))[:1_000] or None

    def _symbol_spans(self) -> list[tuple[int, int, Symbol]]:
        basic = self._basic
        pairs: list[tuple[Definition | Node, Symbol]] = [
            *zip(basic.definitions, basic.reading.symbols[1:], strict=True),
            *self._held_spans,
        ]
        spans = []
        for made, symbol in pairs:
            outer = made.outer if isinstance(made, Definition) else made
            spans.append((outer.start_byte, outer.end_byte, symbol))
        return sorted(spans, key=lambda span: (span[0], -span[1]))

    def defined(self) -> list[tuple[Symbol, int]]:
        """The symbols of the file after the first, each with the byte it begins at."""
        return [(symbol, start) for start, _, symbol in self._spans]

    def owner_at(self, byte: int) -> Symbol:
        """The innermost symbol a place of the file is in."""
        found = self.symbols[0]
        for start, end, symbol in self._spans:
            if start > byte:
                break
            if byte < end:
                found = symbol
        return found

    def scope_at(self, node: Node) -> int:
        """The number of the function a node stands in, 0 for the module."""
        around = node.parent
        while around is not None and around.id not in self._scope_of:
            around = around.parent
        return self._scope_of[around.id] if around is not None else 0

    # --- the functions and classes of the file ------------------------------------------------

    def _number(self) -> None:
        """Give every function a scope and every class a number, before anything refers to them."""
        around: list[tuple[int, int, int | None]] = [(self.root.end_byte + 1, 0, None)]
        for node in self._nodes:
            is_function = node.type in FUNCTIONS
            if not is_function and node.type not in _CLASSES:
                continue
            while node.start_byte >= around[-1][0]:
                around.pop()
            _, scope, within = around[-1]
            symbol = self._defined.get(node.id)
            if is_function:
                index = self._scope_of[node.id] = len(self._scopes)
                known = symbol.id if symbol is not None else None
                own = node.type in ("arrow_function", "method_definition")
                in_object = node.parent is not None and node.parent.type == "object"
                sees = within if own and not in_object else None
                self._scopes.append(_Scope(scope, node, known, sees))
                around.append((node.end_byte, index, sees))
            else:
                number = self._class_of[node.id] = len(self._classes)
                self._classes.append(_Class(node, scope, symbol.id if symbol else None))
                around.append((node.end_byte, scope, number))

    def _read(self) -> None:
        for index, scope in enumerate(self._scopes):
            if index:
                self._parameters(index, scope)
        scopes: list[tuple[int, int]] = [(self.root.end_byte + 1, 0)]
        guards: list[tuple[int, int, int, Expr]] = []  # (start, end, scope, test)
        for node in self._nodes:
            while node.start_byte >= scopes[-1][0]:
                scopes.pop()
            scope = scopes[-1][1]
            kind = node.type
            here = tuple(
                test
                for start, end, of, test in guards
                if of == scope and start <= node.start_byte < end
            )
            if kind in FUNCTIONS:
                self._function(node, scope)
                scopes.append((node.end_byte, self._scope_of[node.id]))
            elif kind in _CLASSES:
                self._class(node, scope)
            elif kind in _FIELDS:
                self._field(node)
            elif kind == "variable_declarator":
                self._declare(node, scope)
            elif kind in ("assignment_expression", "augmented_assignment_expression"):
                self._assign(node, scope, here)
            elif kind == "update_expression":
                self._count(node.child_by_field_name("argument"), scope)
            elif kind == "return_statement":
                value = next((c for c in node.named_children if c.type != "comment"), None)
                self._scopes[scope].returns.append((here, self.expr(value) if value else NOTHING))
            elif kind == "if_statement":
                test = self.expr(node.child_by_field_name("condition"))
                then = node.child_by_field_name("consequence")
                other = node.child_by_field_name("alternative")
                if then is not None:
                    guards.append((then.start_byte, then.end_byte, scope, test))
                if other is not None:
                    guards.append((other.start_byte, other.end_byte, scope, Not(test)))
            elif kind == "for_in_statement":
                each = node.child_by_field_name("left")
                self._bind(each, Other("each"), self._scopes[scope].values, 0)
            elif kind == "catch_clause":
                caught = node.child_by_field_name("parameter")
                self._bind(caught, Other("error"), self._scopes[scope].values, 0)
                guards.append((node.start_byte, node.end_byte, scope, Other("catch")))
            elif kind in ("call_expression", "new_expression"):
                self._call(node, scope)
            elif kind in _ELEMENTS:
                self._element(node, scope)
            elif kind == "import_statement":
                self._import(node)
            elif kind == "export_statement":
                self._export(node)
            elif kind == "pair":
                self._passed(node.child_by_field_name("value"), scope)
            elif kind == "object":
                self.objects.append(node)
            elif kind == "shorthand_property_identifier":
                self._passed(node, scope)
            elif kind == "jsx_expression" and node.named_children:
                self._passed(node.named_children[0], scope)

    def _scope_note(self, scope: _Scope) -> Scope:
        values = {**scope.late, **scope.values}
        for name, value in scope.late.items():
            if scope.values.get(name, NOTHING) == NOTHING:
                values[name] = value
        return Scope(
            parent=scope.parent,
            symbol=scope.symbol,
            within=scope.within,
            values=_lasting(values, scope.changed),
            returns=self._returned(scope),
        )

    def _returned(self, scope: _Scope) -> Expr | None:
        """The returns of a function as one value: `if (a) return x; return y` is `a ? x : y`."""
        body = scope.node.child_by_field_name("body")
        if scope.node.type == "arrow_function" and body is not None:
            if body.type != "statement_block":
                return self.expr(body)
        found = [(guards, value) for guards, value in scope.returns if Other("catch") not in guards]
        made: Expr | None = None
        for guards, value in reversed(found):
            if not guards or made is None:
                made = value
                continue
            for guard in reversed(guards):
                value = If(guard, value, made)
            made = value
        return made

    # --- names -----------------------------------------------------------------------------------

    def _bind(self, pattern: Node | None, value: Expr, into: dict[str, Expr], depth: int) -> None:
        """What each name of a pattern stands for: `{ a, b: c = 1, ...rest }`, `[first]`."""
        if pattern is None or depth > 8:
            return
        kind = pattern.type
        if kind in ("identifier", "shorthand_property_identifier_pattern"):
            name = text_of(pattern)
            of_object = kind != "identifier"
            into.setdefault(name, Member(value, name) if of_object else value)
        elif kind in ("assignment_pattern", "object_assignment_pattern"):
            left, right = pattern.child_by_field_name("left"), pattern.child_by_field_name("right")
            if left is None:
                return
            if left.type == "shorthand_property_identifier_pattern":
                value = Member(value, text_of(left))
                into.setdefault(text_of(left), Either(value, self.expr(right), "??"))
            else:
                self._bind(left, Either(value, self.expr(right), "??"), into, depth + 1)
        elif kind == "object_pattern":
            for child in pattern.named_children:
                if child.type == "pair_pattern":
                    key = key_of(child.child_by_field_name("key"))
                    inner = Member(value, key) if key else Other("?")
                    self._bind(child.child_by_field_name("value"), inner, into, depth + 1)
                elif child.type == "rest_pattern" and child.named_children:
                    self._bind(child.named_children[0], value, into, depth + 1)
                else:
                    self._bind(child, value, into, depth + 1)
        elif kind == "array_pattern":
            position = 0
            named = [child for child in pattern.named_children if child.type != "comment"]
            for child in pattern.children:
                if child.type == ",":
                    position += 1
                elif child.is_named:
                    state = None
                    if position == 0 and len(named) > 1:
                        state = text_of(child) if child.type == "identifier" else "state"
                    self._bind(child, Item(value, Text(str(position)), state), into, depth + 1)

    def _parameters(self, index: int, scope: _Scope) -> None:
        single = scope.node.child_by_field_name("parameter")
        if single is not None:
            scope.values[text_of(single)] = Param(index, 0, text_of(single))
            return
        held = scope.node.child_by_field_name("parameters")
        positions = count()
        for child in held.named_children if held is not None else ():
            if child.type in ("comment", "this_type"):
                continue
            pattern: Node | None = child
            default = None
            if child.type in ("required_parameter", "optional_parameter"):
                pattern = child.child_by_field_name("pattern")
                default = child.child_by_field_name("value")
                if pattern is not None and pattern.type == "this":
                    continue
            elif child.type == "assignment_pattern":
                pattern = child.child_by_field_name("left")
                default = child.child_by_field_name("right")
            position = next(positions)
            if pattern is None:
                continue
            rest = pattern.type == "rest_pattern"
            if rest and pattern.named_children:
                pattern = pattern.named_children[0]
            name = text_of(pattern) if pattern.type == "identifier" else ""
            value: Expr = Param(index, position, name, rest)
            if _is_fetch(child) and (default is None or text_of(default).startswith("(...")):
                value = Either(value, dotted(FETCH), "??")
            elif default is not None:
                value = Either(value, self.expr(default), "??")
            self._bind(pattern, value, scope.values, 0)
            if scope.node.type == "method_definition" and scope.within is not None:
                if any(c.type in ("accessibility_modifier", "readonly") for c in child.children):
                    held_by = self._classes[scope.within]
                    held_by.assigned.setdefault(name, value)
                    if (of := type_name(child.child_by_field_name("type"))) is not None:
                        held_by.types.setdefault(name, of)

    def _declare(self, node: Node, scope: int) -> None:
        value = node.child_by_field_name("value")
        made = self.expr(value) if value is not None else NOTHING
        self._bind(node.child_by_field_name("name"), made, self._scopes[scope].values, 0)
        name = node.child_by_field_name("name")
        if value is not None and scope == 0 and name is not None and name.type == "identifier":
            required = _required(value)
            if required is not None:
                self._add_import(text_of(name), required, None, node)

    def _assign(self, node: Node, scope: int, guards: tuple[Expr, ...]) -> None:
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if left is None or right is None:
            return
        target, value = text_of(left), self.expr(right)
        if node.type == "augmented_assignment_expression":
            is_text = "+=" in _operator(node) and right.type != "number"
            value = Join((dotted(target), value)) if is_text else Other(target)
        if left.type == "identifier":
            holder = self._holder(target, scope)
            if holder is self._scopes[scope]:
                holder.values[target] = _given(left, value, guards, holder.values[target])
            elif holder is not None:  # by an inner function
                holder.changed.add(target)
                if holder.values[target] == NOTHING:  # nothing else gives it a value
                    value = in_place_of(value, Name(target), NOTHING)
                    holder.late.setdefault(target, Within(scope, value))
            return
        if target.startswith("this.") and target.count(".") == 1:
            within = self._scopes[scope].within
            if within is None:
                return
            of, name = self._classes[within], target[5:]
            if of.constructor != scope:
                of.changed.add(name)
                return
            before = of.assigned.get(name, of.members.get(name, NOTHING))
            of.assigned[name] = _given(left, value, guards, before)
        elif target.endswith(".defaults.baseURL"):
            holder = self.expr(left.child_by_field_name("object"))
            if isinstance(holder, Member):
                self._defaults.append((holder.of, value))
        elif scope == 0 and target == "module.exports":
            self.exports["default"] = value
        elif scope == 0 and re.fullmatch(r"(?:module\.)?exports\.[\w$]+", target):
            self.exports[target.rsplit(".", 1)[-1]] = value

    def _holder(self, name: str, scope: int) -> _Scope | None:
        """The scope a name belongs to, seen from another one."""
        found: int | None = scope
        while found is not None and name not in self._scopes[found].values:
            found = self._scopes[found].parent
        return self._scopes[found] if found is not None else None

    def _count(self, counted: Node | None, scope: int) -> None:
        """`page++`: from then on nobody knows it."""
        if counted is None:
            return
        name = text_of(counted)
        within = self._scopes[scope].within
        if name.startswith("this.") and within is not None:
            self._classes[within].changed.add(name[5:])
        elif counted.type == "identifier":
            holder = self._holder(name, scope)
            if holder is not None:
                holder.values[name] = Other(name)

    def _function(self, node: Node, scope: int) -> None:
        name = node.child_by_field_name("name")
        made = Function(self._scope_of[node.id])
        if name is None:
            return
        parent = node.parent
        if node.type == "method_definition":
            if parent is not None and parent.type == "class_body" and parent.parent is not None:
                held = self._classes[self._class_of[parent.parent.id]]
                if text_of(name) == "constructor":
                    held.constructor = made.scope
                else:
                    held.members.setdefault(key_of(name) or "", made)
        elif node.type in ("function_declaration", "generator_function_declaration"):
            self._scopes[scope].values[text_of(name)] = made

    def _class(self, node: Node, scope: int) -> None:
        index = self._class_of[node.id]
        name = node.child_by_field_name("name")
        if name is not None:
            self._scopes[scope].values[text_of(name)] = Class(index)
        for child in node.named_children:
            if child.type == "class_heritage" and child.named_children:
                first = child.named_children[0]
                value = first.child_by_field_name("value") if first.type != "identifier" else first
                if value is not None:
                    self._classes[index].base = self.expr(value)

    def _field(self, node: Node) -> None:
        name = node.child_by_field_name("name") or node.child_by_field_name("property")
        body = node.parent
        index = self._class_of.get(body.parent.id) if body and body.parent else None
        if name is None or index is None:
            return
        value, of = node.child_by_field_name("value"), type_name(node.child_by_field_name("type"))
        of = FETCH if _is_fetch(node) else of
        if value is not None:
            self._classes[index].members[key_of(name) or ""] = self.expr(value)
        if of is not None:
            self._classes[index].types[key_of(name) or ""] = of

    # --- modules ---------------------------------------------------------------------------------

    def _add_import(self, name: str, module: str, imported: str | None, node: Node) -> None:
        line = line_range(node)[0]
        self.imports.append(Import(self.path, None, name, module, imported, 0, line, module))

    def _import(self, node: Node) -> None:
        source = _string(node.child_by_field_name("source"))
        clause = next((c for c in node.named_children if c.type == "import_clause"), None)
        if source is None or clause is None:
            return
        values = self._scopes[0].values

        def bind(name: str, imported: str | None) -> None:
            values[name] = From(source, imported)
            self._add_import(name, source, imported, node)

        for child in clause.named_children:
            if child.type == "identifier":
                bind(text_of(child), "default")
            elif child.type == "namespace_import" and child.named_children:
                bind(text_of(child.named_children[-1]), None)
            elif child.type == "named_imports":
                for one in child.named_children:
                    name = one.child_by_field_name("name")
                    alias = one.child_by_field_name("alias") or name
                    if one.type == "import_specifier" and name is not None and alias is not None:
                        bind(text_of(alias), key_of(name))

    def _export(self, node: Node) -> None:
        source = _string(node.child_by_field_name("source"))
        value = node.child_by_field_name("value")
        declaration = node.child_by_field_name("declaration")
        if value is not None:
            self.exports["default"] = self.expr(value)
        elif declaration is not None:
            names: dict[str, Expr] = {}
            for child in declaration.named_children:
                if child.type == "variable_declarator":
                    self._bind(child.child_by_field_name("name"), NOTHING, names, 0)
            name = declaration.child_by_field_name("name")
            if name is not None:
                names[text_of(name)] = NOTHING
            if any(child.type == "default" for child in node.children) and names:
                self.exports["default"] = Name(next(iter(names)))
                return
            for one in names:
                self.exports[one] = Name(one)
        else:
            clause = next((c for c in node.named_children if c.type == "export_clause"), None)
            space = next((c for c in node.named_children if c.type == "namespace_export"), None)
            if clause is not None:
                for one in clause.named_children:
                    name = one.child_by_field_name("name")
                    alias = one.child_by_field_name("alias") or name
                    if one.type == "export_specifier" and name is not None and alias is not None:
                        local = key_of(name) or ""
                        value_of = From(source, local) if source is not None else Name(local)
                        self.exports[key_of(alias) or ""] = value_of
            elif space is not None and space.named_children and source is not None:
                self.exports[key_of(space.named_children[0]) or ""] = From(source, None)
            elif source is not None:
                self._stars.append(source)

    # --- calls and what is passed on --------------------------------------------------------------

    def _use(self, scope: int, kind: ReferenceKind, text: str, node: Node, value: Expr) -> None:
        if len(text) > _MAX_CALLEE:
            text = f"(...).{text.rsplit('.', 1)[-1]}"[:_MAX_CALLEE]
        if text:
            owner = self.owner_at(node.start_byte).id
            self._used.append((scope, kind, owner, text, line_range(node)[0], value))

    def _call(self, node: Node, scope: int) -> None:
        is_new = node.type == "new_expression"
        called = node.child_by_field_name("constructor") if is_new else _function_of(node)
        if called is None or called.type == "import":
            return
        value = self.expr(node)
        if not isinstance(value, Call | New):
            return
        text = written(called)
        self._use(scope, ReferenceKind.CALL, text, called, value.function)
        arguments = node.child_by_field_name("arguments")
        for argument in arguments.named_children if arguments is not None else ():
            self._passed(argument, scope)
        owner = self.owner_at(called.start_byte).id
        first, last = line_range(node)
        self.sites.append(
            Site(scope, value, first, last, node.start_byte, owner, text[:_MAX_CALLEE])
        )

    def _element(self, node: Node, scope: int) -> None:
        name = node.child_by_field_name("name")
        if name is None:
            return
        text = written(name)
        self.elements.append(Element(node, scope, text))
        if text[:1].isupper() or "." in text:
            self._use(scope, ReferenceKind.CALL, text, name, dotted(text))
            given = Call(dotted(text), (Object(tuple(self._attributes(node))),))
            owner = self.owner_at(node.start_byte).id
            first, last = line_range(node)
            self.sites.append(
                Site(scope, given, first, last, node.start_byte, owner, text[:_MAX_CALLEE], True)
            )

    def _attributes(self, node: Node) -> Iterator[tuple[str | None, Expr]]:
        """The properties a tag gives to its component: `path="/users"`, `{...rest}`."""
        for child in node.named_children:
            if child.type == "jsx_attribute" and child.named_children:
                key, *values = child.named_children
                value = values[0] if values else None
                if value is not None and value.type == "jsx_expression":
                    value = next((c for c in value.named_children if c.type != "comment"), None)
                yield text_of(key), Flag(True) if not values else self.expr(value)
            elif child.type == "jsx_expression" and child.named_children:
                spread = child.named_children[0]
                if spread.type == "spread_element" and spread.named_children:
                    yield None, self.expr(spread.named_children[0])

    def _passed(self, node: Node | None, scope: int) -> None:
        """A name of the module that is handed on, not called: perhaps a function."""
        node = bare(node)
        if node is None:
            return
        if node.type not in ("identifier", "member_expression", "shorthand_property_identifier"):
            return
        text = written(node)
        if re.fullmatch(r"[\w$]+(?:\.[\w$]+)*", text) is None:
            return
        self._use(scope, ReferenceKind.PASSED, text, node, dotted(text))

    def _references(self) -> tuple[tuple[Reference, ...], tuple[tuple[int, Expr], ...]]:
        """What each symbol calls, passes on and is based on; a name it uses twice is listed once.
        What is passed on counts only when the file defines or imports it."""
        made: dict[tuple[str, ReferenceKind, str], tuple[Reference, tuple[int, Expr]]] = {}
        for scope, kind, owner, text, line, value in self._used:
            if kind is ReferenceKind.PASSED and not self._of_module(text.split(".")[0], scope):
                continue
            key = (owner, kind, text)
            if key not in made:
                reference = Reference(kind=kind, owner=owner, ref=Ref(text), line=line, text=text)
                made[key] = (reference, (scope, value))
        found = list(made.values())
        found += [
            (replace(reference, ref=Ref(reference.ref.name)), (0, dotted(reference.ref.name)))
            for reference in self._basic.reading.references
            if reference.kind is ReferenceKind.BASE
        ]
        return tuple(r for r, _ in found), tuple(name for _, name in found)

    def _of_module(self, name: str, scope: int | None) -> bool:
        while scope:
            if name in self._scopes[scope].values:
                return False
            scope = self._scopes[scope].parent
        return name in self._scopes[0].values

    # --- expressions -----------------------------------------------------------------------------

    def expr(self, node: Node | None, depth: int = 0) -> Expr:
        node = bare(node)
        if node is None:
            return NOTHING
        if depth > _MAX_DEPTH:
            return Other("...")
        kind = node.type
        below = depth + 1
        if kind in ("identifier", "shorthand_property_identifier", "this", "super"):
            return Name(text_of(node))
        if kind in ("undefined", "null"):
            return NOTHING
        if kind == "string":
            return Text((_string(node) or "")[:_MAX_TEXT])
        if kind == "template_string":
            return Join(tuple(self._template(node, below)))
        if kind == "number":
            return Text(text_of(node))
        if kind in ("true", "false"):
            return Flag(kind == "true")
        if kind == "member_expression":
            name = node.child_by_field_name("property")
            of = self.expr(node.child_by_field_name("object"), below)
            return Member(of, text_of(name) if name is not None else "")
        if kind == "subscript_expression":
            of = self.expr(node.child_by_field_name("object"), below)
            return Item(of, self.expr(node.child_by_field_name("index"), below))
        if kind == "call_expression":
            return self._called(node, below)
        if kind == "new_expression":
            made = self.expr(node.child_by_field_name("constructor"), below)
            return New(made, self._arguments(node, below))
        if kind == "binary_expression":
            return self._binary(node, below)
        if kind == "ternary_expression":
            parts = (node.child_by_field_name(n) for n in ("condition", "consequence"))
            test, then = (self.expr(part, below) for part in parts)
            return If(test, then, self.expr(node.child_by_field_name("alternative"), below))
        if kind == "unary_expression" and _operator(node) == "!":
            return Not(self.expr(node.child_by_field_name("argument"), below))
        if kind == "object":
            return Object(tuple(self._entries(node, below)))
        if kind == "array":
            return Array(tuple(self.expr(c, below) for c in node.named_children))
        if kind in FUNCTIONS and node.id in self._scope_of:
            return Function(self._scope_of[node.id])
        if kind in _CLASSES and node.id in self._class_of:
            return Class(self._class_of[node.id])
        if kind in ("assignment_expression", "yield_expression"):
            inner = node.child_by_field_name("right") or next(iter(node.named_children), None)
            return self.expr(inner, below)
        return Other(" ".join(text_of(node)[:80].split()))

    def _template(self, node: Node, depth: int) -> list[Expr]:
        parts: list[Expr] = []
        for child in node.named_children:
            if child.type == "template_substitution":
                parts.append(self.expr(next(iter(child.named_children), None), depth))
            elif child.type == "escape_sequence":
                parts.append(Text(_unescaped(text_of(child))))
            else:
                parts.append(Text(text_of(child)[:_MAX_TEXT]))
        return parts

    def _arguments(self, node: Node, depth: int) -> tuple[Expr, ...]:
        held = node.child_by_field_name("arguments")
        if held is None or held.type != "arguments":
            return ()
        return tuple(self.expr(c, depth) for c in held.named_children if c.type != "comment")

    def _called(self, node: Node, depth: int) -> Expr:
        function = _function_of(node)
        arguments = self._arguments(node, depth)
        if function is not None and arguments and isinstance(arguments[0], Text):
            if function.type == "import":
                return From(arguments[0].value, None)
            if function.type == "identifier" and text_of(function) == "require":
                return From(arguments[0].value, None)
        return Call(self.expr(function, depth), arguments)

    def _binary(self, node: Node, depth: int) -> Expr:
        operator = _operator(node)
        left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
        if operator == "+":
            parts = summands(node)
            kinds = {part.type for part in parts if part is not None}
            if "number" not in kinds or kinds & {"string", "template_string"}:
                return Join(tuple(self.expr(part, depth) for part in parts))
        if operator in ("||", "??", "&&"):
            return Either(self.expr(left, depth), self.expr(right, depth), operator)
        if operator in ("==", "==="):
            return Same(self.expr(left, depth), self.expr(right, depth))
        if operator in ("!=", "!=="):
            return Not(Same(self.expr(left, depth), self.expr(right, depth)))
        return Other(" ".join(text_of(node)[:80].split()))

    def _entries(self, node: Node, depth: int) -> list[tuple[str | None, Expr]]:
        found: list[tuple[str | None, Expr]] = []
        for child in node.named_children:
            if child.type == "pair":
                key = key_of(child.child_by_field_name("key"))
                if key is not None:
                    found.append((key, self.expr(child.child_by_field_name("value"), depth)))
            elif child.type == "shorthand_property_identifier":
                found.append((text_of(child), Name(text_of(child))))
            elif child.type == "method_definition":
                key = key_of(child.child_by_field_name("name"))
                if key is not None:
                    found.append((key, Function(self._scope_of[child.id])))
            elif child.type == "spread_element":
                inner = next(iter(child.named_children), None)
                found.append((None, self.expr(inner, depth)))
        return found


# --- small things about nodes ---------------------------------------------------------------------


def _given(left: Node, value: Expr, guards: Sequence[Expr], before: Expr) -> Expr:
    """What a name or a field holds after an assignment that stands under conditions. What the right
    side and the conditions call by its name is what it held until then."""
    name = dotted(text_of(left))
    held = before if is_small(before) else Other(text_of(left))
    value = in_place_of(value, name, held)
    for guard in reversed(guards):
        value = If(in_place_of(guard, name, held), value, before)
    return value


def _lasting(values: Mapping[str, Expr], changed: Collection[str]) -> Mapping[str, Expr]:
    """The values with those marked that are given another one at another time."""
    marked = {
        name: First(value, name)
        for name, value in values.items()
        if name in changed and not isinstance(value, Function | Class | Within)
    }
    return {**values, **marked}


def bare(node: Node | None) -> Node | None:
    """An expression without brackets, `await` and what only the types need."""
    while node is not None and node.type in WRAPPED:
        inner = [child for child in node.named_children if child.type != "comment"]
        if not inner:
            return None
        node = inner[-1] if node.type == "type_assertion" else inner[0]
    return node


def _function_of(call: Node) -> Node | None:
    """What a call calls. In `void api<User>("/me")` the grammar takes `void api` for it."""
    function = call.child_by_field_name("function")
    if (
        function is not None
        and function.type == "unary_expression"
        and _operator(function) == "void"
    ):
        return function.child_by_field_name("argument")
    return function


def _is_fetch(declared: Node) -> bool:
    """Whether a parameter or a field is `fetch` by its type: `fetcher: typeof fetch`."""
    kind = declared.child_by_field_name("type")
    return kind is not None and _TYPE_OF_FETCH.fullmatch(text_of(kind)) is not None


def is_sum(node: Node) -> bool:
    return node.type == "binary_expression" and _operator(node) == "+"


def summands(node: Node) -> list[Node | None]:
    """The parts of `a + b + c`, which is a tree that leans to the left."""
    parts: list[Node | None] = []
    current: Node | None = node
    while current is not None and is_sum(current):
        parts.append(current.child_by_field_name("right"))
        current = bare(current.child_by_field_name("left"))
    return [current, *reversed(parts)]


def type_name(node: Node | None) -> str | None:
    """The name of the type of something: `Repository` of `: Repository<User> | null`; None for a
    type without one name."""
    while node is not None and node.type in ("type_annotation", "parenthesized_type"):
        node = next(iter(node.named_children), None)
    if node is None:
        return None
    if node.type == "generic_type":
        node = node.child_by_field_name("name")
    elif node.type == "union_type":
        cases = [c for c in _cases(node) if text_of(c) not in ("null", "undefined")]
        return type_name(cases[0]) if len(cases) == 1 else None
    if node is not None and node.type in ("type_identifier", "nested_type_identifier"):
        return "".join(text_of(node).split())
    return None


def _cases(node: Node) -> Iterator[Node]:
    """The types of `A | B | C`, which is a tree."""
    for child in node.named_children:
        if child.type == "union_type":
            yield from _cases(child)
        else:
            yield child


def _operator(node: Node) -> str:
    operator = node.child_by_field_name("operator")
    return text_of(operator) if operator is not None else ""


def _unescaped(text: str) -> str:
    inside = text[1:]
    return _ESCAPES.get(inside, inside if len(inside) == 1 else "")


def _string(node: Node | None) -> str | None:
    if node is None or node.type != "string":
        return None
    return "".join(
        _unescaped(text_of(child)) if child.type == "escape_sequence" else text_of(child)
        for child in node.named_children
    )


def key_of(node: Node | None) -> str | None:
    """The name of a property or of what is imported; None when it is computed."""
    if node is None or node.type == "computed_property_name":
        return None
    return _string(node) if node.type == "string" else text_of(node)


def _required(node: Node) -> str | None:
    """The module of `require("./x")`."""
    function = node.child_by_field_name("function")
    arguments = node.child_by_field_name("arguments")
    if node.type != "call_expression" or function is None or text_of(function) != "require":
        return None
    return _string(next(iter(arguments.named_children), None)) if arguments is not None else None


def _is_client(node: Node) -> bool:
    """`axios.create(...)`, by its spelling."""
    function = node.child_by_field_name("function")
    return (
        function is not None
        and re.fullmatch(r"\w*[aA]xios\w*\.create", written(function)) is not None
    )
