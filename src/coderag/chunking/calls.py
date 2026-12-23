"""The calls a piece of code makes, and whether their target can be told by name (K4, step 5).

A chunk lists the callee of every call in its own lines as written, with arguments left
out: "client.get", "self._build", "a.b().c", '"...".join'. Each name is listed once, in
order of appearance. Calls in a signature (defaults, annotations, base classes) and in
decorators are not part of the list: they are what `signature`, `routes` and `dependencies`
say. A nested function counts like any other code of its unit, except for its own signature
and decorators.

Every call also gets a category that says how far a static reading gets, without types:
the target of `json.dumps` is a known import, the target of `response.json` depends on what
`response` is. This is for measuring and for the symbol graph later; chunks do not store it,
and it is worked out only when asked for (`FileCalls.calls`).
"""

import bisect
from dataclasses import dataclass
from enum import StrEnum

from tree_sitter import Node

from coderag.chunking.builtin_names import BUILTIN_NAMES
from coderag.chunking.imports import STATEMENT_NODES, bindings_of
from coderag.parsing.python import capture, compile_query

_SCOPES = ("function_definition", "class_definition")
_TARGET_CONTAINERS = frozenset(
    {
        "pattern_list",
        "tuple_pattern",
        "list_pattern",
        "list_splat_pattern",
        "dictionary_splat_pattern",
    }
)
_CALLS = compile_query("(call) @call")


class CallCategory(StrEnum):
    # The target is known by name alone:
    BUILTIN = "builtin"  # len(x), dict.fromkeys(x)
    IMPORTED = "imported"  # json.dumps(x), Depends(f): known up to the import
    MODULE_DEFINITION = "module_definition"  # helper(x), Model.build(x): defined in this file
    SELF_METHOD = "self_method"  # self.run(), where the class itself defines run
    # Resolvable with the class hierarchy, not by name:
    SUPER = "super"  # super().__init__()
    # The target depends on types or values that are not visible:
    INSTANCE = "instance"  # response.json(): a parameter, local or module variable
    SELF_OTHER = "self_other"  # self.run() not defined in the class, self.client.get()
    LOCAL = "local"  # callback(x): a parameter or local variable
    VARIABLE = "variable"  # handler(x): a module variable
    CHAINED = "chained"  # a.b().c(), (await f()).g()
    OTHER = "other"  # x[0](), (lambda: 1)(), "text".join(x)
    UNKNOWN = "unknown"  # a name that is nowhere in sight (a star import, a global)

    @property
    def is_resolved(self) -> bool:
        return self in (
            CallCategory.BUILTIN,
            CallCategory.IMPORTED,
            CallCategory.MODULE_DEFINITION,
            CallCategory.SELF_METHOD,
        )


@dataclass(frozen=True, slots=True)
class Call:
    line: int  # 1-based line the call starts on
    name: str  # the callee as written, arguments left out
    category: CallCategory


def _text(node: Node | None) -> str:
    return "" if node is None or node.text is None else node.text.decode("utf-8", "replace")


def callee_name(node: Node) -> str:
    """The callee as written: calls become (), subscripts [], odd operands <expr> or "..."."""
    suffixes: list[str] = []
    while True:
        kind = node.type
        if kind == "attribute":
            suffixes.append("." + _text(node.child_by_field_name("attribute")))
            inner = node.child_by_field_name("object")
        elif kind == "call":
            suffixes.append("()")
            inner = node.child_by_field_name("function")
        elif kind == "subscript":
            suffixes.append("[]")
            inner = node.child_by_field_name("value")
        elif kind in ("parenthesized_expression", "await") and len(node.named_children) == 1:
            inner = node.named_children[0]
        elif kind == "identifier":
            return _text(node) + "".join(reversed(suffixes))
        elif kind in ("string", "concatenated_string"):
            return '"..."' + "".join(reversed(suffixes))
        else:
            return "<expr>" + "".join(reversed(suffixes))
        if inner is None:
            return "<expr>" + "".join(reversed(suffixes))
        node = inner


def _is_signature_or_decorator(call: Node) -> bool:
    """Is the call in a decorator, or in a def or class outside its body (parameters,
    return type, base classes)?"""
    child = call
    parent = call.parent
    while parent is not None:
        kind = parent.type
        if kind == "decorator":
            return True
        if kind in _SCOPES:
            body = parent.child_by_field_name("body")
            return body is None or body.id != child.id
        child = parent
        parent = parent.parent
    return False


def _context(call: Node) -> tuple[Node | None, Node | None]:
    """(outermost enclosing function, innermost enclosing class) of a call."""
    function = cls = None
    parent = call.parent
    while parent is not None:
        if parent.type == "function_definition":
            function = parent
        elif parent.type == "class_definition" and cls is None:
            cls = parent
        parent = parent.parent
    return function, cls


def _root_of(node: Node) -> Node:
    """The leftmost operand of an attribute chain: a.b.c -> a."""
    while node.type == "attribute":
        inner = node.child_by_field_name("object")
        if inner is None:
            break
        node = inner
    return node


def _target_names(target: Node | None) -> list[str]:
    """Names a target binds: x, (a, b), [a, *rest]; not attributes or subscripts."""
    if target is None:
        return []
    if target.type == "identifier":
        return [_text(target)]
    if target.type in _TARGET_CONTAINERS:
        return [name for child in target.named_children for name in _target_names(child)]
    return []


def _local_names(function: Node) -> frozenset[str]:
    """Parameters and variables of a function and of the functions inside it."""
    names: set[str] = set()
    stack = [function]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind in _SCOPES:
            names.update(_target_names(node.child_by_field_name("name")))
        elif kind in ("parameters", "lambda_parameters"):
            for parameter in node.named_children:
                if parameter.type in ("default_parameter", "typed_default_parameter"):
                    target = parameter.child_by_field_name("name")
                elif parameter.type == "typed_parameter" and parameter.named_children:
                    target = parameter.named_children[0]
                else:  # a bare name, *args or **kwargs; separators bind nothing
                    target = parameter
                names.update(_target_names(target))
        elif kind in ("assignment", "augmented_assignment", "for_statement", "for_in_clause"):
            names.update(_target_names(node.child_by_field_name("left")))
        elif kind == "named_expression":
            names.update(_target_names(node.child_by_field_name("name")))
        elif kind == "as_pattern_target":
            names.update(_target_names(node.named_children[0] if node.named_children else None))
        stack.extend(node.children)
    return frozenset(names)


def _module_names(root: Node) -> tuple[frozenset[str], frozenset[str]]:
    """(functions and classes, variables) defined at module level, also under if/try."""
    definitions: set[str] = set()
    variables: set[str] = set()
    stack = [root]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind in _SCOPES:
            definitions.update(_target_names(node.child_by_field_name("name")))
        elif kind == "expression_statement":
            for child in node.named_children:
                if child.type in ("assignment", "augmented_assignment"):
                    variables.update(_target_names(child.child_by_field_name("left")))
        elif kind in STATEMENT_NODES:
            if kind == "for_statement":
                variables.update(_target_names(node.child_by_field_name("left")))
            stack.extend(node.named_children)
    return frozenset(definitions), frozenset(variables)


def _methods(class_node: Node) -> frozenset[str]:
    body = class_node.child_by_field_name("body")
    names: set[str] = set()
    for child in body.named_children if body is not None else ():
        definition = child
        if child.type == "decorated_definition":
            definition = child.child_by_field_name("definition")
        if definition is not None and definition.type == "function_definition":
            names.add(_text(definition.child_by_field_name("name")))
    return frozenset(names)


class FileCalls:
    """Every call of one file that belongs in a chunk's `calls`."""

    def __init__(self, root: Node) -> None:
        self._root = root
        found = []
        for node in capture(_CALLS, root).get("call", ()):
            callee = node.child_by_field_name("function")
            if callee is not None and not _is_signature_or_decorator(node):
                found.append((node.start_byte, -node.end_byte, node, callee))
        # Source order; of calls that start together, the outer one first (a.b().c before a.b).
        found.sort(key=lambda item: item[:2])
        self._nodes = [(node, callee) for _, _, node, callee in found]
        # A later start in the source is never on an earlier line, so this is sorted.
        self._lines = [node.start_point.row + 1 for node, _ in self._nodes]
        self._names = [callee_name(callee) for _, callee in self._nodes]
        self._classified: tuple[Call, ...] | None = None

    def names_in(self, first_line: int, last_line: int) -> tuple[str, ...]:
        """The callees of the calls starting on first_line..last_line, once each, in order."""
        start = bisect.bisect_left(self._lines, first_line)
        end = bisect.bisect_right(self._lines, last_line)
        return tuple(dict.fromkeys(self._names[start:end]))

    @property
    def calls(self) -> tuple[Call, ...]:
        """Every call with its category, in source order."""
        if self._classified is None:
            self._classified = self._classify_all()
        return self._classified

    def _classify_all(self) -> tuple[Call, ...]:
        self._imported = frozenset(bindings_of(self._root, include_nested=True))
        self._definitions, self._variables = _module_names(self._root)
        self._locals: dict[int, frozenset[str]] = {}
        self._class_methods: dict[int, frozenset[str]] = {}
        calls = []
        for (node, callee), line, name in zip(self._nodes, self._lines, self._names, strict=True):
            function, cls = _context(node)
            calls.append(Call(line, name, self._classify(callee, function, cls)))
        return tuple(calls)

    def _classify(self, callee: Node, function: Node | None, cls: Node | None) -> CallCategory:
        if callee.type == "identifier":
            return self._classify_name(_text(callee), function, attribute=False)
        if callee.type != "attribute":
            return CallCategory.OTHER
        root = _root_of(callee)
        if root.type == "call":
            inner = root.child_by_field_name("function")
            return CallCategory.SUPER if _text(inner) == "super" else CallCategory.CHAINED
        if root.type != "identifier":
            return CallCategory.OTHER
        name = _text(root)
        if name in ("self", "cls"):
            # Only self.method(...) can be read off the class; self.a.b(...) cannot.
            if root.parent is not None and root.parent.id == callee.id and cls is not None:
                method = _text(callee.child_by_field_name("attribute"))
                if method in self._methods_of(cls):
                    return CallCategory.SELF_METHOD
            return CallCategory.SELF_OTHER
        return self._classify_name(name, function, attribute=True)

    def _classify_name(self, name: str, function: Node | None, *, attribute: bool) -> CallCategory:
        if function is not None and name in self._locals_of(function):
            return CallCategory.INSTANCE if attribute else CallCategory.LOCAL
        if name in self._definitions:
            return CallCategory.MODULE_DEFINITION
        if name in self._imported:
            return CallCategory.IMPORTED
        if name in self._variables:
            return CallCategory.INSTANCE if attribute else CallCategory.VARIABLE
        if name in BUILTIN_NAMES:
            return CallCategory.BUILTIN
        return CallCategory.UNKNOWN

    def _locals_of(self, function: Node) -> frozenset[str]:
        if function.id not in self._locals:
            self._locals[function.id] = _local_names(function)
        return self._locals[function.id]

    def _methods_of(self, cls: Node) -> frozenset[str]:
        if cls.id not in self._class_methods:
            self._class_methods[cls.id] = _methods(cls)
        return self._class_methods[cls.id]
