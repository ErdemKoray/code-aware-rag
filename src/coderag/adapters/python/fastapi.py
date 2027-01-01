"""The `fastapi` extractor: the routes and the dependencies a piece of code declares (K5, K6).

A route is an `Endpoint` of the adapter contract, a dependency a `Binding` that requires.

A route is a decorator of the form `@<receiver>.<method>("<path>", ...)` on a function:
`@app.get("/items")`, `@router.post("/users/", response_model=User)`, `@app.websocket("/ws")`,
`@app.api_route("/x", methods=["GET", "POST"])`. Only the spelling is read, the receiver is
not checked to be a FastAPI or APIRouter, so a look-alike such as `@cache.get("key")` would be
taken for a route too (the corpus has none). The path is taken as written: a router's prefix
(`APIRouter(prefix=...)`, `include_router(..., prefix=...)`) is not visible from the decorator. A
path that is not a plain string literal (an f-string, a variable) gives no route, and neither does
an api_route whose methods cannot be read. When the project is linked every route gets the whole
paths it has (`routers`), also those that a file alone does not show.

A dependency is a call of Depends(...) or Security(...) in one of four places: the default of
a parameter (`db = Depends(get_db)`), an `Annotated[T, Depends(f)]` annotation, a
`dependencies=[...]` argument (of a route decorator, FastAPI(), APIRouter(), include_router())
and a parameter annotated with a same-file alias of such an Annotated, `SessionDep =
Annotated[Session, Depends(get_session)]`, which is read as the Depends it stands for. Any
other call (a plain assignment, the `return params.Depends(...)` inside FastAPI's own
Depends function) is left out. The target is written as in the source, compressed to one
line; for a bare `Depends()` it is the annotation of the parameter. Which
module `Depends` comes from is not checked.

An alias of another file is followed when the project is linked, through the import and never by
its name: the parameter then has a dependency derived from the alias.

Nothing here checks what a name stands for, so every fact is of medium confidence.
"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from tree_sitter import Node

from coderag.adapters.contract import Extraction
from coderag.adapters.python.expressions import Site
from coderag.adapters.python.link import PythonLinker
from coderag.adapters.python.routers import ROUTE_DECORATORS, Routing, router_sites
from coderag.adapters.python.syntax import (
    PythonFile,
    arguments_of,
    dotted_names,
    function_nodes,
)
from coderag.adapters.records import (
    MODULE,
    Binding,
    Concept,
    Confidence,
    Endpoint,
    Extracted,
    Fact,
    Location,
    Ref,
    Role,
    Symbol,
    SymbolKind,
    UrlPath,
)
from coderag.chunking.calls import callee_name
from coderag.chunking.definition import literal_string, one_line
from coderag.chunking.model import FASTAPI_MECHANISM, DependencyKind, DependencyVia
from coderag.parsing.python import capture, compile_query, line_range

NAME = "fastapi"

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


def _endpoints_of(decorator: Node, handler: str, path: str) -> list[Endpoint]:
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
    if receiver is None or name not in ROUTE_DECORATORS:
        return []
    url = _path_of(arguments)
    if url is None:
        return []
    if name == "api_route":
        methods = _methods_of(arguments)
    else:
        methods = [name.upper()]
    return [
        Endpoint(
            location=Location(path, *line_range(decorator)),
            framework=NAME,
            confidence=Confidence.MEDIUM,
            method=method,
            path=UrlPath.of(url),
            handler=Ref(handler),
            group=Ref(callee_name(receiver)),
        )
        for method in methods
    ]


def find_routes(file: PythonFile) -> list[Extracted]:
    """The routes declared in a file, in source order."""
    found = []
    for decorator in capture(_DECORATORS, file.root).get("decorator", ()):
        definition = decorator.parent
        if definition is None or definition.type != "decorated_definition":
            continue
        function = definition.child_by_field_name("definition")
        if function is None or function.type != "function_definition":
            continue
        handler = _text(function.child_by_field_name("name"))
        if handler:  # error recovery can leave a function without a name
            found += [
                Extracted(endpoint, definition.start_byte)
                for endpoint in _endpoints_of(decorator, handler, file.path)
            ]
    return found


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


# alias name -> its definitions by the id of their Annotated node: (line, [(kind, target)])
_Aliases = dict[str, dict[int, tuple[int, list[tuple[DependencyKind, str | None]]]]]


def _binding(
    location: Location, kind: DependencyKind, target: str | None, via: DependencyVia
) -> Binding:
    return Binding(
        location=location,
        framework=NAME,
        confidence=Confidence.MEDIUM,
        role=Role.REQUIRE,
        mechanism=f"{FASTAPI_MECHANISM}{kind.value}",
        provider=None if target is None else Ref(target),
        via=via.value,
    )


def find_dependencies(file: PythonFile) -> list[Extracted]:
    """The Depends and Security calls of a file, in source order."""
    if b"Depends" not in file.source and b"Security" not in file.source:
        return []
    found: list[tuple[int, Extracted]] = []  # (where it starts in the source, the dependency)
    aliases: _Aliases = {}
    for call in capture(_CALLS, file.root).get("call", ()):
        kind = _dependency_kind(call)
        context = _context(call) if kind is not None else None
        if kind is None or context is None:
            continue
        target = _target_of(call, context, file.source)
        location = Location(file.path, *line_range(call))
        binding = _binding(location, kind, target, context.via)
        found.append((call.start_byte, Extracted(binding, _owner(call))))
        if context.annotated is not None:
            alias = _alias_name(context.annotated)
            if alias is not None:
                name, alias_line = alias
                slot = aliases.setdefault(name, {})
                slot.setdefault(context.annotated.id, (alias_line, []))[1].append((kind, target))
    if aliases:
        found += _alias_uses(file, aliases)
    found.sort(key=lambda item: item[0])  # stable: what starts together stays in order
    return [extracted for _, extracted in found]


def _alias_uses(file: PythonFile, aliases: _Aliases) -> Iterator[tuple[int, Extracted]]:
    """A parameter annotated with an alias of its file depends on what the alias stands for."""
    sorted_aliases = {
        name: sorted(definitions.values(), key=lambda item: item[0])
        for name, definitions in aliases.items()
    }
    for parameter in capture(_PARAMETERS, file.root).get("parameter", ()):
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
                    location = Location(file.path, line, line)
                    binding = _binding(location, kind, target, DependencyVia.ALIAS)
                    yield node.start_byte, Extracted(binding, owner)
            stack.extend(node.children)


# --- the extractor ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AnnotationName:
    """A name in the annotation of a parameter: it may be an alias of another file."""

    function: str  # the qualified name of the function
    function_line: int
    name: str
    line: int


@dataclass(frozen=True, slots=True)
class FastApiNotes:
    """What is looked at again when the project is linked."""

    annotations: tuple[AnnotationName, ...] = ()
    sites: tuple[Site, ...] = ()  # the calls that make and join routes


def _annotation_names(file: PythonFile) -> tuple[AnnotationName, ...]:
    if file.tree is None:
        return ()
    return tuple(
        AnnotationName(qualname, function.lineno, name, line)
        for qualname, function in function_nodes(file.tree)
        for argument in arguments_of(function)
        for name, line in dotted_names(argument.annotation)
    )


class FastApiExtractor:
    name = NAME
    version = 2  # whole paths, mounts and `add_api_route`
    capabilities = frozenset({Concept.ENDPOINT, Concept.BINDING, Concept.MOUNT})

    def extract(self, file: PythonFile) -> Extraction:
        facts = (*find_routes(file), *find_dependencies(file))
        return Extraction(facts, FastApiNotes(_annotation_names(file), router_sites(file)))

    def link(self, linker: PythonLinker) -> Iterator[Fact]:
        notes: dict[str, FastApiNotes] = {
            reading.path: reading.notes[self.name]
            for reading in linker.readings
            if self.name in reading.notes
        }
        yield from self._aliases(linker, notes)
        sites = {path: note.sites for path, note in notes.items() if note.sites}
        yield from Routing(linker, sites, self.name).facts()

    @staticmethod
    def _aliases(linker: PythonLinker, notes: dict[str, FastApiNotes]) -> Iterator[Fact]:
        """A parameter annotated with an alias of another file depends on what the alias stands
        for (the same-file case is found in the file itself). The alias is found through the
        import, never by its name."""
        stands_for = _alias_bindings(linker)
        if not stands_for:
            return
        for reading in linker.readings:
            for use in notes[reading.path].annotations if reading.path in notes else ():
                alias = linker.resolve(reading.path, use.function, use.name).target
                bindings = stands_for.get(alias or "", ())
                if not bindings or linker.symbol(alias or "").path == reading.path:
                    continue
                owner = _function_at(linker, reading.path, use)
                if owner is None:
                    continue
                for binding in bindings:
                    yield Binding(
                        location=Location(reading.path, use.line, use.line),
                        framework=NAME,
                        confidence=binding.confidence,
                        owner=owner.id,
                        derived_from=(alias or "", binding.id),
                        role=binding.role,
                        mechanism=binding.mechanism,
                        provider=binding.provider,
                        via=DependencyVia.ALIAS.value,
                    )


def _alias_bindings(linker: PythonLinker) -> dict[str, list[Binding]]:
    """The id of each alias -> the dependencies written in it."""
    of_module: dict[str, list[Binding]] = defaultdict(list)
    for fact in linker.facts:
        if isinstance(fact, Binding) and fact.via == DependencyVia.ANNOTATED and fact.owner:
            of_module[fact.owner].append(fact)
    found = {}
    for reading in linker.readings:
        aliases = [symbol for symbol in reading.symbols if symbol.kind is SymbolKind.ALIAS]
        if not aliases:
            continue
        written = of_module[linker.named(reading.path, MODULE)[0].id]
        for alias in aliases:
            found[alias.id] = [
                b for b in written if alias.start_line <= b.location.start_line <= alias.end_line
            ]
    return found


def _function_at(linker: PythonLinker, path: str, use: AnnotationName) -> Symbol | None:
    """The function a parameter belongs to; the last one of its name when none is on its line."""
    owners = [
        symbol
        for symbol in linker.named(path, use.function)
        if symbol.kind in (SymbolKind.FUNCTION, SymbolKind.METHOD)
    ]
    on_line = (s for s in owners if s.start_line <= use.function_line <= s.end_line)
    return next(on_line, owners[-1] if owners else None)
