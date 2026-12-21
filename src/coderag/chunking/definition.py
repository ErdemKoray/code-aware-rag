"""What a definition says about itself: signature, decorators and docstring (K1, K3).

Signature and decorators are rendered on one line. Whitespace between tokens is collapsed
(string literals are left alone), padding inside brackets is dropped, comments are dropped,
and the trailing comma of a parameter or argument list goes. The long description of a parameter,
Annotated[int, Doc("...")], is shortened to Doc(...), and so is the text of a
deprecated("...") next to it: FastAPI.__init__ alone has a 30 KB signature, nearly all of
it these descriptions.

A docstring is the string a definition or a module starts with, without its indentation
(inspect.cleandoc); the exact text stays in the chunk's text.
"""

import ast
import inspect
import warnings
from collections.abc import Iterator
from dataclasses import dataclass

from tree_sitter import Node

_OPENING = frozenset({b"(", b"[", b"{"})
_CLOSING = frozenset({b")", b"]", b"}"})
# A trailing comma in these lists never changes the meaning (unlike in a tuple).
_TRAILING_COMMA_LISTS = frozenset({"parameters", "lambda_parameters", "argument_list"})
# In a subscript only with two or more items: x[a,] is a tuple index, x[a, b,] is x[a, b].
_TRAILING_COMMA_SUBSCRIPTS = frozenset({"subscript", "type_parameter"})
# Calls whose arguments are a long description text.
_DESCRIPTIONS = frozenset({b"Doc", b"deprecated"})


@dataclass(frozen=True, slots=True)
class _Piece:
    """A token, or a string literal, of the source."""

    start: int
    end: int
    text: bytes


def _is_description_call(node: Node) -> bool:
    if node.type != "call":
        return False
    function = node.child_by_field_name("function")
    arguments = node.child_by_field_name("arguments")
    return (
        function is not None
        and function.text is not None
        and function.text.split(b".")[-1] in _DESCRIPTIONS
        and arguments is not None
        and arguments.type == "argument_list"
        and bool(arguments.named_children)
    )


def _pieces(root: Node) -> Iterator[_Piece]:
    """The pieces of a node in source order, without comments and trailing commas."""
    # Iterative, because long expression chains make very deep trees.
    stack: list[Node | _Piece] = [root]
    while stack:
        item = stack.pop()
        if isinstance(item, _Piece):
            yield item
            continue
        node = item
        if node.type == "comment":
            continue
        if node.child_count == 0 or node.type == "string":
            yield _Piece(node.start_byte, node.end_byte, node.text or b"")
            continue
        if _is_description_call(node):
            arguments = node.child_by_field_name("arguments")
            assert arguments is not None  # _is_description_call checked it
            stack.append(_Piece(arguments.start_byte, arguments.end_byte, b"(...)"))
            stack.append(node.children[0])
            continue
        children = list(node.children)
        if len(children) >= 3 and children[-2].type == ",":
            commas = sum(child.type == "," for child in children)
            if (node.type in _TRAILING_COMMA_LISTS and children[-1].type == ")") or (
                node.type in _TRAILING_COMMA_SUBSCRIPTS and children[-1].type == "]" and commas >= 2
            ):
                del children[-2]
        stack.extend(reversed(children))


def _render(nodes: list[Node], source: bytes) -> str:
    """The nodes on one line: the gaps between pieces become one space, or nothing."""
    out: list[bytes] = []
    previous: _Piece | None = None
    for node in nodes:
        for piece in _pieces(node):
            if previous is not None:
                # Whitespace, a comment or a line continuation between two pieces. A dropped
                # trailing comma only ever sits in front of a closing bracket, i.e. tight.
                gap = source[previous.end : piece.start]
                tight = previous.text in _OPENING or piece.text in _CLOSING
                if gap and not tight:
                    out.append(b" ")
            out.append(piece.text)
            previous = piece
    return b"".join(out).decode("utf-8", errors="replace").strip()


def one_line(node: Node, source: bytes) -> str:
    """The source of any node on one line, the way a signature is written."""
    return _render([node], source)


def signature_of(definition: Node, source: bytes) -> str:
    """The def or class line(s) of a function_definition or class_definition, on one line."""
    body = definition.child_by_field_name("body")
    header = [
        child for child in definition.children if body is None or child.start_byte < body.start_byte
    ]
    return _render(header, source)


def literal_string(node: Node) -> str | None:
    """The value of a string literal node, as Python reads it; None for anything else.

    Escapes are resolved and neighbouring strings joined ("a" "b" is "ab"). An f-string
    or a bytes literal has no fixed text, so it gives None. An odd escape such as "\\d"
    only warns, and the warning is not shown.
    """
    if node.type not in ("string", "concatenated_string") or node.text is None:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            value = ast.literal_eval(node.text.decode("utf-8", errors="replace"))
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None
    return value if isinstance(value, str) else None


def _docstring_in(scope: Node) -> tuple[str, int] | None:
    """(cleaned text, 1-based first line) of the string a block or module starts with."""
    first = next((child for child in scope.named_children if child.type != "comment"), None)
    if first is None or first.type != "expression_statement" or not first.named_children:
        return None
    literal = first.named_children[0]
    value = literal_string(literal)
    if value is None:
        return None
    cleaned = inspect.cleandoc(value)
    return (cleaned, literal.start_point.row + 1) if cleaned else None


def docstring_of(definition: Node) -> str | None:
    """The docstring of a function_definition or class_definition."""
    body = definition.child_by_field_name("body")
    found = _docstring_in(body) if body is not None else None
    return found[0] if found else None


def module_docstring_of(root: Node) -> tuple[str, int] | None:
    """(docstring, 1-based first line) of a module, if it starts with one."""
    return _docstring_in(root)


def decorators_of(outer: Node, source: bytes) -> tuple[str, ...]:
    """The decorators of a decorated_definition, without the "@"; none for another node."""
    if outer.type != "decorated_definition":
        return ()
    found = []
    for decorator in outer.named_children:
        if decorator.type != "decorator":
            continue
        expression = [child for child in decorator.named_children if child.type != "comment"]
        found.append(_render(expression, source))
    return tuple(found)
