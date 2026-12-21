"""Which of a file's imports a piece of its code uses (step 4).

A chunk lists the imports for the names that occur in its own lines, as short lines that
name only what is used: "from fastapi import Depends, FastAPI". Imports inside functions
and classes are not listed (they are in the text of the chunk that holds them); neither is
"from x import *" (the names it binds are unknown) nor "from __future__ import ...".

Names are matched by spelling, without scopes: a parameter called like an import counts as
a use. That over-reports in about one chunk in 200 and never misses a use.
"""

import bisect
import re
from dataclasses import dataclass

from tree_sitter import Node

from coderag.parsing.python import capture, compile_query

_SCOPES = frozenset({"function_definition", "class_definition"})
# The nodes that can hold a statement, and so an import. Expressions never do.
STATEMENT_NODES = frozenset(
    {
        "module",
        "block",
        "if_statement",
        "elif_clause",
        "else_clause",
        "try_statement",
        "except_clause",
        "except_group_clause",
        "finally_clause",
        "with_statement",
        "for_statement",
        "while_statement",
        "match_statement",
        "case_clause",
        "decorated_definition",
        "function_definition",
        "class_definition",
    }
)
# Parents under which an identifier is a name being bound (a target or a parameter), or
# a part of an import.
_BINDING_PARENTS = frozenset(
    {
        "pattern_list",
        "tuple_pattern",
        "list_pattern",
        "as_pattern_target",
        "list_splat_pattern",
        "dictionary_splat_pattern",
        "lambda_parameters",
        "parameters",
        "dotted_name",
        "aliased_import",
        "import_statement",
        "import_from_statement",
    }
)
# The nodes an annotation is made of; a string anywhere else is not an annotation.
_ANNOTATION_NODES = frozenset(
    {
        "type",
        "type_parameter",
        "generic_type",
        "union_type",
        "constrained_type",
        "member_type",
        "splat_type",
        "subscript",
        "binary_operator",
        "list",
        "tuple",
        "parenthesized_expression",
    }
)
_NAME_IN_STRING = re.compile(r"(?<![\w.])[A-Za-z_]\w*")
_IDENTIFIERS_AND_STRINGS = compile_query("(identifier) @identifier (string) @string")


@dataclass(frozen=True, slots=True)
class _Binding:
    """What an import binds, and how to write the import."""

    module: str  # the module of "from <module> import ...", or the dotted name of "import"
    name: str  # what is imported: after "import" for "from", the dotted name otherwise
    alias: str | None
    is_from: bool

    def render_name(self) -> str:
        return self.name if self.alias is None else f"{self.name} as {self.alias}"


def _text(node: Node | None) -> str:
    return "" if node is None or node.text is None else node.text.decode("utf-8", "replace")


def _is(node: Node, other: Node | None) -> bool:
    return other is not None and node.id == other.id


def bindings_of(root: Node, *, include_nested: bool = False) -> dict[str, list[_Binding]]:
    """Names bound by imports, in source order; by default only outside functions and classes
    (also under if/try)."""
    found: dict[str, list[_Binding]] = {}
    stack = [root]
    while stack:
        node = stack.pop()
        kind = node.type
        if kind == "import_statement":
            for child in node.named_children:
                if child.type == "dotted_name":
                    module = _text(child)
                    found.setdefault(module.split(".")[0], []).append(
                        _Binding(module, module, None, False)
                    )
                elif child.type == "aliased_import":
                    module = _text(child.child_by_field_name("name"))
                    alias = _text(child.child_by_field_name("alias"))
                    found.setdefault(alias, []).append(_Binding(module, module, alias, False))
        elif kind == "import_from_statement":
            module = _text(node.child_by_field_name("module_name"))
            if module != "__future__":
                for child in node.children_by_field_name("name"):
                    if child.type == "aliased_import":
                        name = _text(child.child_by_field_name("name"))
                        alias = _text(child.child_by_field_name("alias"))
                        found.setdefault(alias, []).append(_Binding(module, name, alias, True))
                    else:
                        name = _text(child)
                        found.setdefault(name, []).append(_Binding(module, name, None, True))
        elif kind in STATEMENT_NODES and (include_nested or kind not in _SCOPES):
            stack.extend(reversed(node.named_children))
    return found


def _is_use(node: Node) -> bool:
    """Does this identifier read a name, rather than spell an attribute, a keyword or a binding?"""
    parent = node.parent
    if parent is None:
        return True
    kind = parent.type
    if kind == "attribute":
        return not _is(node, parent.child_by_field_name("attribute"))
    if kind in ("keyword_argument", "default_parameter", "typed_default_parameter"):
        return not _is(node, parent.child_by_field_name("name"))
    if kind in _SCOPES or kind == "named_expression":
        return not _is(node, parent.child_by_field_name("name"))
    if kind == "typed_parameter":
        return not _is(node, parent.named_children[0])
    if kind in ("assignment", "for_statement", "for_in_clause"):
        return not _is(node, parent.child_by_field_name("left"))
    return kind not in _BINDING_PARENTS


def _is_forward_reference(string: Node) -> bool:
    """A string that is itself (part of) an annotation: x: "Foo", list["Foo"], a | "Foo".

    Not a string argument of a call such as Doc("..."), not a Literal["..."] value and not
    the metadata after the first item of an Annotated[...].
    """
    in_annotation = False
    child = string
    parent = string.parent
    while parent is not None and parent.type in _ANNOTATION_NODES:
        kind = parent.type
        head = ""
        items: list[Node] | None = None
        if kind == "type":
            in_annotation = True
        elif kind == "type_parameter" and parent.parent is not None:
            head = _text(parent.parent.named_children[0]).split(".")[-1]
            items = parent.named_children
        elif kind == "subscript":
            head = _text(parent.child_by_field_name("value")).split(".")[-1]
            items = parent.children_by_field_name("subscript")
        if items is not None:
            if head == "Literal":
                return False
            if head == "Annotated" and items and not _is(child, items[0]):
                return False
        child = parent
        parent = parent.parent
    return in_annotation


class FileImports:
    """The imports of one file and where its code uses them."""

    def __init__(self, root: Node) -> None:
        self._bindings = bindings_of(root)
        # (line, name) of every use of an imported name, in line order.
        self._uses: list[tuple[int, str]] = []
        if self._bindings:
            self._collect_uses(root)
            self._uses.sort()
        self._lines = [line for line, _ in self._uses]

    def _collect_uses(self, root: Node) -> None:
        by_bytes = {name.encode(): name for name in self._bindings}
        found = capture(_IDENTIFIERS_AND_STRINGS, root)
        for node in found.get("identifier", ()):
            name = by_bytes.get(node.text or b"")
            if name is not None and _is_use(node):
                self._uses.append((node.start_point.row + 1, name))
        for node in found.get("string", ()):
            if _is_forward_reference(node):
                row = node.start_point.row + 1
                for token in _NAME_IN_STRING.findall(_text(node)):
                    if token in self._bindings:
                        self._uses.append((row, token))

    def used_in(self, first_line: int, last_line: int) -> tuple[str, ...]:
        """Import lines for the names used on first_line..last_line, in source order."""
        start = bisect.bisect_left(self._lines, first_line)
        end = bisect.bisect_right(self._lines, last_line)
        used = {name for _, name in self._uses[start:end]}
        if not used:
            return ()
        # A plain import is a line of its own; the names imported from one module share a
        # line, placed where the first of them is bound. Several bindings of one name (a
        # try/except fallback) are all listed.
        slots: dict[tuple[bool, str], list[str]] = {}
        for name, bindings in self._bindings.items():  # insertion order is source order
            if name not in used:
                continue
            for binding in bindings:
                key = (
                    binding.is_from,
                    binding.module if binding.is_from else binding.render_name(),
                )
                items = slots.setdefault(key, [])
                if binding.is_from and binding.render_name() not in items:
                    items.append(binding.render_name())
        return tuple(
            f"from {module} import {', '.join(items)}" if is_from else f"import {module}"
            for (is_from, module), items in slots.items()
        )
