import hashlib
from dataclasses import dataclass
from enum import StrEnum

from coderag.adapters.records import Binding, Endpoint, Fact


class ChunkKind(StrEnum):
    MODULE = "module"  # module-level code that is not a function or class
    FUNCTION = "function"
    CLASS = "class"  # a class without methods, kept whole
    CLASS_HEADER = "class_header"  # a class up to its first method
    METHOD = "method"
    CLASS_BLOCK = "class_block"  # class-level code between or after methods
    DOC_SECTION = "doc_section"  # a section of a Markdown document (S23)
    SECTION = "section"  # a part of a file that is not code: YAML, JSON, SQL, ... (S26)


class DependencyKind(StrEnum):
    DEPENDS = "Depends"
    SECURITY = "Security"


class DependencyVia(StrEnum):
    DEFAULT = "default"  # x = Depends(f)
    ANNOTATED = "annotated"  # x: Annotated[T, Depends(f)], also the alias definition itself
    DEPENDENCIES = "dependencies"  # dependencies=[Depends(f)] on a route, app or router
    ALIAS = "alias"  # x: SessionDep, where SessionDep = Annotated[T, Depends(f)] in the same file


# What FastAPI calls the facts of the adapter contract (`Chunk.facts`): a route is an `Endpoint`, a
# dependency a `Binding`. Both carry the source line they come from. A fact whose line is outside
# the chunk's own start_line..end_line was inherited from the unit the chunk is a part of
# (its decorators and signature); one inside it comes from the chunk's own content.

FASTAPI_MECHANISM = "fastapi."  # the mechanism of its bindings: "fastapi.Depends"


@dataclass(frozen=True, slots=True, kw_only=True)
class Route:
    """A route declared by a decorator such as @app.get("/items")."""

    method: str  # upper case: "GET", "POST", ..., "WEBSOCKET"
    path: str  # as written in the decorator; prefixes of routers are not applied
    handler: str  # name of the decorated function
    receiver: str  # the object the decorator is called on, e.g. "app" or "router"
    line: int  # 1-based line of the decorator

    def __post_init__(self) -> None:
        if not self.method or self.method != self.method.upper():
            raise ValueError(f"route method must be upper case, got {self.method!r}")
        if not self.handler:
            raise ValueError("route needs a handler")
        if self.line < 1:
            raise ValueError(f"invalid line {self.line}")


@dataclass(frozen=True, slots=True, kw_only=True)
class Dependency:
    """A Depends(...) or Security(...) call."""

    kind: DependencyKind
    # The callable as written (a name, a dotted name or a short expression). For a bare
    # Depends() it is the annotation of the parameter; None when there is none.
    target: str | None
    via: DependencyVia
    line: int  # 1-based line of the call

    def __post_init__(self) -> None:
        if self.target is not None and not self.target:
            raise ValueError("dependency target must not be empty")
        if self.line < 1:
            raise ValueError(f"invalid line {self.line}")


def route_of(endpoint: Endpoint) -> Route:
    return Route(
        method=endpoint.method,
        path=endpoint.path.raw,
        handler=endpoint.handler.name,
        receiver=endpoint.group.name if endpoint.group is not None else "",
        line=endpoint.location.start_line,
    )


def dependency_of(binding: Binding) -> Dependency:
    return Dependency(
        kind=DependencyKind(binding.mechanism.removeprefix(FASTAPI_MECHANISM)),
        target=binding.provider.name if binding.provider is not None else None,
        via=DependencyVia(binding.via),
        line=binding.location.start_line,
    )


def make_chunk_id(
    path: str, qualname: str | None, kind: ChunkKind, text: str, occurrence: int = 1
) -> str:
    """Content-based chunk id: it does not change when the code only moves to other lines.

    occurrence numbers chunks that are otherwise identical, in source order: the first
    gets the plain digest, later ones get "-2", "-3" and so on.
    """
    if occurrence < 1:
        raise ValueError("occurrence must be >= 1")
    # NUL cannot appear in a path or a name, so the parts cannot run into each other.
    payload = "\0".join((path, qualname or "", kind.value, text))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return digest if occurrence == 1 else f"{digest}-{occurrence}"


# kw_only: later sprints add fields with defaults without breaking existing callers.
@dataclass(frozen=True, slots=True, kw_only=True)
class Chunk:
    id: str
    path: str  # relative to the repo root, "/" separated
    kind: ChunkKind
    # The dotted name inside the file, the headings above a section of documentation or the keys of
    # a section of a configuration file; None only for module chunks, for what comes before the
    # first heading of a document and for plain text.
    qualname: str | None
    start_line: int  # 1-based, inclusive
    end_line: int  # 1-based, inclusive
    text: str  # exactly the source lines start_line..end_line
    context: str  # path, name and class signature; added to the text when embedding
    is_test: bool
    has_error: bool  # the file this chunk comes from has syntax errors
    defined_names: tuple[str, ...] = ()  # definitions without a chunk of their own
    part: int = 1  # 1-based index when a unit is split for size
    part_count: int = 1
    # What defines the unit: the same on every part of a split unit. None / empty for
    # module and class_block chunks, which are not definitions (a module docstring is the
    # exception: it is carried by the module chunk that holds it).
    signature: str | None = None  # def or class line(s), whitespace collapsed
    docstring: str | None = None  # cleaned text
    decorators: tuple[str, ...] = ()  # decorator expressions without "@"
    # What the content of this chunk (this part) uses.
    imports: tuple[str, ...] = ()  # minimal import lines for the names used
    calls: tuple[str, ...] = ()  # callee names as written, once each, in order
    # What the extractors of the adapter found: in the unit's own decorators and signature (every
    # part) and in this part's own lines; see the note above Route.
    facts: tuple[Fact, ...] = ()
    # Of documentation: the files of the repository the lines pull in, which are not in the text.
    includes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not 1 <= self.start_line <= self.end_line:
            raise ValueError(f"invalid line range {self.start_line}-{self.end_line}")
        # Citations rely on this: the text and the line range must describe the same lines.
        if self.text.count("\n") != self.end_line - self.start_line:
            raise ValueError("text must hold exactly the lines start_line..end_line")
        if not 1 <= self.part <= self.part_count:
            raise ValueError(f"invalid part {self.part}/{self.part_count}")
        nameless = self.kind is ChunkKind.MODULE or (
            self.kind in (ChunkKind.DOC_SECTION, ChunkKind.SECTION) and self.qualname is None
        )
        if (self.qualname is None) != nameless:
            raise ValueError("module chunks have no qualname; code definitions need one")
        if self.signature == "" or self.docstring == "":
            raise ValueError("signature and docstring are None or not empty")
        undefined = (
            ChunkKind.MODULE,
            ChunkKind.CLASS_BLOCK,
            ChunkKind.DOC_SECTION,
            ChunkKind.SECTION,
        )
        if self.kind in undefined and (self.signature is not None or self.decorators):
            raise ValueError("only definitions have a signature and decorators")

    @property
    def routes(self) -> tuple[Route, ...]:
        """The endpoints among the facts, in the words of FastAPI."""
        return tuple(route_of(fact) for fact in self.facts if isinstance(fact, Endpoint))

    @property
    def dependencies(self) -> tuple[Dependency, ...]:
        """The bindings of FastAPI among the facts."""
        return tuple(
            dependency_of(fact)
            for fact in self.facts
            if isinstance(fact, Binding) and fact.mechanism.startswith(FASTAPI_MECHANISM)
        )

    @property
    def size_bytes(self) -> int:
        """UTF-8 size of the text; the chunk size limit applies to this."""
        return len(self.text.encode("utf-8"))
