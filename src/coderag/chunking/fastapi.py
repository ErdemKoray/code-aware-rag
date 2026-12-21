"""FastAPI enrichment: the routes and the dependencies a piece of code declares (K5, K6).

A route is a decorator of the form `@<receiver>.<method>("<path>", ...)` on a function:
`@app.get("/items")`, `@router.post("/users/", response_model=User)`, `@app.websocket("/ws")`,
`@app.api_route("/x", methods=["GET", "POST"])`. Only the spelling is read, the receiver is
not checked to be a FastAPI or APIRouter, so a look-alike such as `@cache.get("key")` would be
taken for a route too (the corpus has none). The path is taken as written; a router's prefix
(`APIRouter(prefix=...)`, `include_router(..., prefix=...)`) is not applied, since it is not
visible from the decorator. A path that is not a plain string literal (an f-string, a
variable) gives no route, and neither does an api_route whose methods cannot be read.

A dependency is a call of Depends(...) or Security(...) in one of four places: the default of
a parameter (`db = Depends(get_db)`), an `Annotated[T, Depends(f)]` annotation, a
`dependencies=[...]` argument (of a route decorator, FastAPI(), APIRouter(), include_router())
and a parameter annotated with a same-file alias of such an Annotated, `SessionDep =
Annotated[Session, Depends(get_session)]`, which is read as the Depends it stands for. Any
other call (a plain assignment, the `return params.Depends(...)` inside FastAPI's own
Depends function) is left out. The target is written as in the source, compressed to one
line; for a bare `Depends()` it is the annotation of the parameter. Aliases of other files
are not followed. Which module `Depends` comes from is not checked.

A chunk carries the routes and dependencies of its unit's own decorators and signature, on
every part of the unit, and those declared in its own lines, such as a route of a function
defined inside a test.
"""

import bisect
from dataclasses import dataclass

from tree_sitter import Node

from coderag.chunking.calls import callee_name
from coderag.chunking.definition import literal_string, one_line
from coderag.chunking.model import Dependency, DependencyKind, DependencyVia, Route
from coderag.parsing.python import capture, compile_query

_HTTP_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
_DECORATORS = compile_query("(decorator) @decorator")
_CALLS = compile_query("(call) @call")
_PARAMETERS = compile_query("[(typed_parameter) (typed_default_parameter)] @parameter")
_MAX_TARGET = 100  # a longer target expression is cut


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


# --- dependencies ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Context:
    via: DependencyVia
    annotated: Node | None = None  # the Annotated[...] the call is in
    parameter: Node | None = None  # the typed_default_parameter the call is the default of


def _dependency_kind(call: Node) -> DependencyKind | None:
    function = call.child_by_field_name("function")
    if function is None:
        return None
    if function.type == "identifier":
        name = _text(function)
    elif function.type == "attribute":
        name = _text(function.child_by_field_name("attribute"))
    else:
        return None
    try:
        return DependencyKind(name)
    except ValueError:
        return None


def _is_annotated(node: Node) -> bool:
    """Is this generic_type or subscript an Annotated[...]?"""
    if node.type == "generic_type" and node.named_children:
        head = node.named_children[0]
    elif node.type == "subscript":
        head = node.child_by_field_name("value")
    else:
        return False
    return _text(head).split(".")[-1] == "Annotated"


def _annotated_items(node: Node) -> list[Node]:
    if node.type == "subscript":
        return node.children_by_field_name("subscript")
    return node.named_children[1].named_children if len(node.named_children) > 1 else []


def _context(call: Node) -> _Context | None:
    """How a Depends call is used, if it is used in one of the four recognised ways."""
    child = call
    parent = call.parent
    while parent is not None:
        kind = parent.type
        if kind == "keyword_argument":
            if _text(parent.child_by_field_name("name")) == "dependencies":
                return _Context(DependencyVia.DEPENDENCIES)
        elif kind in ("generic_type", "subscript"):
            if _is_annotated(parent):
                return _Context(DependencyVia.ANNOTATED, annotated=parent)
        elif kind in ("default_parameter", "typed_default_parameter"):
            value = parent.child_by_field_name("value")
            if value is not None and value.id == child.id:
                return _Context(DependencyVia.DEFAULT, parameter=parent)
        elif kind in ("function_definition", "class_definition", "module"):
            return None
        child = parent
        parent = parent.parent
    return None


def _short(text: str) -> str:
    return text if len(text) <= _MAX_TARGET else text[: _MAX_TARGET - 3] + "..."


def _target_of(call: Node, context: _Context, source: bytes) -> str | None:
    """The callable: the first argument (or dependency=), else the annotation of the parameter."""
    arguments = call.child_by_field_name("arguments")
    target: Node | None = None
    for argument in arguments.named_children if arguments is not None else ():
        if argument.type == "comment":
            continue
        if argument.type != "keyword_argument":
            target = argument
            break
        if _text(argument.child_by_field_name("name")) == "dependency":
            target = argument.child_by_field_name("value")
            break
    if target is None:  # a bare Depends(): FastAPI calls the class the parameter is annotated with
        if context.parameter is not None:
            target = context.parameter.child_by_field_name("type")
        elif context.annotated is not None:
            items = _annotated_items(context.annotated)
            target = items[0] if items else None
    text = one_line(target, source) if target is not None else ""
    return _short(text) if text else None


def _owner(node: Node) -> int | None:
    """Where the definition starts whose decorators or signature hold the node, if any."""
    child = node
    parent = node.parent
    while parent is not None:
        kind = parent.type
        if kind == "decorator":
            return parent.parent.start_byte if parent.parent is not None else None
        if kind == "function_definition":
            body = parent.child_by_field_name("body")
            if body is not None and body.id == child.id:
                return None
            outer = parent.parent
            if outer is None or outer.type != "decorated_definition":
                outer = parent
            return outer.start_byte
        if kind == "class_definition":
            return None
        child = parent
        parent = parent.parent
    return None


def _alias_name(annotated: Node) -> tuple[str, int] | None:
    """(name, line) if the Annotated[...] is the whole value of `Name = ...` or `type Name = ...`"""
    holder = annotated.parent
    if holder is not None and holder.type == "assignment":
        left = holder.child_by_field_name("left")
        right = holder.child_by_field_name("right")
        if left is not None and left.type == "identifier" and right is not None:
            if right.id == annotated.id:
                return _text(left), holder.start_point.row + 1
    if holder is not None and holder.type == "type" and holder.parent is not None:
        statement = holder.parent
        if statement.type == "type_alias_statement" and statement.named_children:
            if statement.named_children[-1].id == holder.id:
                return _text(statement.named_children[0]), statement.start_point.row + 1
    return None


# (where it starts in the source, order of discovery, the dependency, owner)
_Found = list[tuple[int, int, Dependency, int | None]]
# alias name -> its definitions by the id of their Annotated node: (line, [(kind, target)])
_Aliases = dict[str, dict[int, tuple[int, list[tuple[DependencyKind, str | None]]]]]


class FileDependencies:
    """The Depends and Security calls of one file."""

    def __init__(self, root: Node, source: bytes) -> None:
        found: _Found = []
        aliases: _Aliases = {}
        mentioned = b"Depends" in source or b"Security" in source
        for call in capture(_CALLS, root).get("call", ()) if mentioned else ():
            kind = _dependency_kind(call)
            context = _context(call) if kind is not None else None
            if kind is None or context is None:
                continue
            target = _target_of(call, context, source)
            line = call.start_point.row + 1
            record = Dependency(kind=kind, target=target, via=context.via, line=line)
            found.append((call.start_byte, len(found), record, _owner(call)))
            if context.annotated is not None:
                alias = _alias_name(context.annotated)
                if alias is not None:
                    name, alias_line = alias
                    slot = aliases.setdefault(name, {})
                    slot.setdefault(context.annotated.id, (alias_line, []))[1].append(
                        (kind, target)
                    )
        if aliases:
            self._add_alias_uses(root, aliases, found)
        found.sort(key=lambda item: item[:2])
        self._dependencies = [record for _, _, record, _ in found]
        self._own: dict[int, list[int]] = {}
        for index, (_, _, _, owner) in enumerate(found):
            if owner is not None:
                self._own.setdefault(owner, []).append(index)
        self._lines = [record.line for record in self._dependencies]

    @staticmethod
    def _add_alias_uses(root: Node, aliases: _Aliases, found: _Found) -> None:
        """A parameter annotated with an alias depends on what the alias stands for."""
        sorted_aliases = {
            name: sorted(definitions.values(), key=lambda item: item[0])
            for name, definitions in aliases.items()
        }
        for parameter in capture(_PARAMETERS, root).get("parameter", ()):
            annotation = parameter.child_by_field_name("type")
            if annotation is None:
                continue
            owner = _owner(parameter)
            stack = [annotation]
            while stack:
                node = stack.pop()
                if node.type == "identifier" and _text(node) in sorted_aliases:
                    line = node.start_point.row + 1
                    definitions = sorted_aliases[_text(node)]
                    # The nearest definition above the use, else the first one.
                    chosen = [d for d in definitions if d[0] <= line][-1:] or definitions[:1]
                    for kind, target in chosen[0][1]:
                        record = Dependency(
                            kind=kind, target=target, via=DependencyVia.ALIAS, line=line
                        )
                        found.append((node.start_byte, len(found), record, owner))
                stack.extend(node.children)

    def in_part(
        self, first_line: int, last_line: int, definition: Node | None = None
    ) -> tuple[Dependency, ...]:
        """Dependencies declared on first_line..last_line, and those in the decorators and
        signature of `definition` (the decorated_definition or function the part belongs to)."""
        start = bisect.bisect_left(self._lines, first_line)
        end = bisect.bisect_right(self._lines, last_line)
        wanted = set(range(start, end))
        if definition is not None:
            wanted.update(self._own.get(definition.start_byte, ()))
        return tuple(self._dependencies[index] for index in sorted(wanted))
