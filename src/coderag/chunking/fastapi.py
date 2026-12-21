"""FastAPI enrichment: the routes a piece of code declares (K5, step 6).

A route is a decorator of the form `@<receiver>.<method>("<path>", ...)` on a function:
`@app.get("/items")`, `@router.post("/users/", response_model=User)`, `@app.websocket("/ws")`,
`@app.api_route("/x", methods=["GET", "POST"])`. Only the spelling is read, the receiver is
not checked to be a FastAPI or APIRouter, so a look-alike such as `@cache.get("key")` would be
taken for a route too (the corpus has none). The path is taken as written; a router's prefix
(`APIRouter(prefix=...)`, `include_router(..., prefix=...)`) is not applied, since it is not
visible from the decorator. A path that is not a plain string literal (an f-string, a
variable) gives no route, and neither does an api_route whose methods cannot be read.

A chunk carries the routes of its unit's own decorators, on every part of the unit, and the
routes declared in its own lines, such as those of a function defined inside a test.
"""

import bisect

from tree_sitter import Node

from coderag.chunking.calls import callee_name
from coderag.chunking.definition import literal_string
from coderag.chunking.model import Route
from coderag.parsing.python import capture, compile_query

_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
_DECORATORS = compile_query("(decorator) @decorator")


def _text(node: Node | None) -> str:
    return "" if node is None or node.text is None else node.text.decode("utf-8", "replace")


def _methods_of(arguments: Node) -> list[str]:
    """The methods an api_route names: its methods=[...] strings, or GET when it has none."""
    for argument in arguments.named_children:
        if (
            argument.type == "keyword_argument"
            and _text(argument.child_by_field_name("name")) == "methods"
        ):
            value = argument.child_by_field_name("value")
            items = (
                value.named_children
                if value is not None and value.type in ("list", "tuple", "set")
                else []
            )
            texts = (literal_string(item) for item in items)
            return [text.upper() for text in texts if text]
    return ["GET"]


def _path_of(arguments: Node) -> str | None:
    """The path: the first positional argument, or path=, if it is a plain string literal."""
    found: Node | None = None
    for argument in arguments.named_children:
        if argument.type == "comment":
            continue
        if argument.type != "keyword_argument":
            found = argument
            break
        if _text(argument.child_by_field_name("name")) == "path":
            found = argument.child_by_field_name("value")
            break
    return None if found is None else literal_string(found)


def routes_of(decorator: Node, handler: str) -> list[Route]:
    """The routes a decorator declares for the function `handler`; none if it is no route."""
    expression = next(
        (child for child in decorator.named_children if child.type != "comment"), None
    )
    if expression is None or expression.type != "call":
        return []
    function = expression.child_by_field_name("function")
    arguments = expression.child_by_field_name("arguments")
    if function is None or function.type != "attribute" or arguments is None:
        return []
    name = _text(function.child_by_field_name("attribute"))
    receiver = function.child_by_field_name("object")
    if receiver is None or not (name in _HTTP_METHODS or name in ("websocket", "api_route")):
        return []
    path = _path_of(arguments)
    if path is None:
        return []
    if name == "api_route":
        methods = _methods_of(arguments)
    else:
        methods = [name.upper()]
    line = decorator.start_point.row + 1
    return [
        Route(method=method, path=path, handler=handler, receiver=callee_name(receiver), line=line)
        for method in methods
    ]


class FileRoutes:
    """The routes declared in one file."""

    def __init__(self, root: Node) -> None:
        self._routes: list[Route] = []
        # Indexes into _routes of the routes of each decorated definition, by where it starts.
        self._own: dict[int, list[int]] = {}
        for decorator in capture(_DECORATORS, root).get("decorator", ()):
            definition = decorator.parent
            if definition is None or definition.type != "decorated_definition":
                continue
            function = definition.child_by_field_name("definition")
            if function is None or function.type != "function_definition":
                continue
            found = routes_of(decorator, _text(function.child_by_field_name("name")))
            for route in found:
                self._own.setdefault(definition.start_byte, []).append(len(self._routes))
                self._routes.append(route)
        # Decorators come in source order, so the lines are sorted.
        self._lines = [route.line for route in self._routes]

    def in_part(
        self, first_line: int, last_line: int, definition: Node | None = None
    ) -> tuple[Route, ...]:
        """Routes declared on first_line..last_line, and those of the decorators of `definition`
        (the decorated_definition or function the part belongs to), in source order."""
        start = bisect.bisect_left(self._lines, first_line)
        end = bisect.bisect_right(self._lines, last_line)
        wanted = set(range(start, end))
        if definition is not None:
            wanted.update(self._own.get(definition.start_byte, ()))
        return tuple(self._routes[index] for index in sorted(wanted))
