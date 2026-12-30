"""What an adapter is (S25, docs/adapters.md): the interfaces, and what passes through them.

A language adapter reads one file at a time (`read`) and then ties the names of a whole project
together (`link`). It alone makes the chunks and the symbols of a file. The frameworks used in the
file are recognised by its extractors, which make facts and nothing else.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from coderag.adapters.records import (
    CONTRACT_VERSION,
    Concept,
    Extracted,
    Fact,
    Import,
    Ref,
    Reference,
    Symbol,
)
from coderag.chunking.model import Chunk


class ContractError(Exception):
    """An adapter cannot be used with this version of the contract."""


@dataclass(frozen=True, slots=True)
class ReadOptions:
    max_chunk_bytes: int
    # The repository, for a reader that must know whether another file exists. It never reads one.
    root: Path | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class FileReading:
    """What a reader makes of one file. Only the chunks are required."""

    path: str  # relative to the repository root, "/" separated
    adapter: str  # the name of what read it
    chunks: tuple[Chunk, ...]
    module: str = ""  # the name other files import it by, if the language has one
    symbols: tuple[Symbol, ...] = ()
    imports: tuple[Import, ...] = ()
    references: tuple[Reference, ...] = ()
    facts: tuple[Fact, ...] = ()
    # What the adapter and its extractors want to find again when they link, by their names.
    notes: Mapping[str, Any] = field(default_factory=dict)

    @property
    def has_error(self) -> bool:
        return any(chunk.has_error for chunk in self.chunks)


@dataclass(frozen=True, slots=True)
class Project:
    """The unit names are resolved in: what one manifest (pyproject.toml, package.json, .csproj)
    describes. A repository can hold several."""

    readings: Sequence[FileReading]
    root: str = ""  # relative to the repository; empty for all of it
    manifest: str | None = None
    # The text of the files the adapter asked for with `configures`, by path, of the whole
    # repository: a setting can stand above the unit (since 1.2).
    configs: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Links:
    """The imports, references and facts of a project with their names resolved, and the facts
    that only several files together show. Nothing a reading holds is missing here."""

    imports: tuple[Import, ...] = ()
    references: tuple[Reference, ...] = ()
    facts: tuple[Fact, ...] = ()


class Linker(Protocol):
    """What a language adapter lends to its extractors while it links a project."""

    readings: Sequence[FileReading]  # sorted by path
    facts: Sequence[Fact]  # of all readings, resolved

    def named(self, path: str, qualname: str) -> Sequence[Symbol]:
        """The definitions of a name in a file, in source order."""
        ...

    def symbol(self, symbol_id: str) -> Symbol: ...

    def resolve(self, path: str, scope: str | None, name: str) -> Ref:
        """A name as written in a file, in the scope of the symbol with qualified name `scope`."""
        ...


@dataclass(frozen=True, slots=True)
class Extraction:
    facts: tuple[Extracted, ...] = ()
    notes: Any = None  # what the extractor wants to find again when it links; compared by value


class Extractor(Protocol):
    """Recognises one framework in the files of one language."""

    name: str  # the `framework` of its facts
    version: int  # goes up when the same file gives other facts than before
    capabilities: frozenset[Concept]  # what it looks for; it gives nothing else

    def extract(self, file: Any) -> Extraction:
        """The facts of a file, in source order. `file` is what the adapter parsed it to."""
        ...

    def link(self, linker: Linker) -> Iterable[Fact]:
        """The facts that follow from records of several files, each with its `derived_from`."""
        ...


class LanguageAdapter(Protocol):
    """Reads the files of one language.

    Optional parts, asked for with `getattr`: `grammars`, the packages its grammars come from (1.1);
    `configures(path)`, whether linking needs the text of a configuration file, and
    `units(readings, configs)`, the projects its files belong to (both 1.2).
    """

    name: str
    version: int  # goes up when the same input gives another output than before
    contract: str  # the version of the contract it is written for
    language: str
    extractors: tuple[Extractor, ...]

    def claims(self, path: str) -> bool:
        """Whether the file is one of its language."""
        ...

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        """Everything one file says. Never raises because of the content."""
        ...

    def link(self, project: Project) -> Links:
        """Resolve the names of a project. Keeps nothing and changes nothing it is given."""
        ...


def capabilities(adapter: LanguageAdapter) -> frozenset[Concept]:
    """The concepts an adapter looks for: those of its extractors."""
    return frozenset(c for extractor in adapter.extractors for c in extractor.capabilities)


def check_adapter(adapter: LanguageAdapter) -> None:
    """Refuse an adapter written for another major version, or one whose names collide."""
    major = CONTRACT_VERSION.partition(".")[0]
    if adapter.contract.partition(".")[0] != major:
        raise ContractError(
            f"{adapter.name} is written for version {adapter.contract} of the adapter contract, "
            f"this is {CONTRACT_VERSION}"
        )
    names = [adapter.name, *(extractor.name for extractor in adapter.extractors)]
    if len(set(names)) != len(names):
        raise ContractError(f"{adapter.name}: a name is used twice in {', '.join(names)}")
