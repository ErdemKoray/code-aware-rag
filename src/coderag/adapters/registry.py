"""The readers there are: which one reads a file, and the linking of what they read (S25).

Three layers (S26): the adapters, which know their language; the basic readers, for code in a
language that has no adapter; the section readers, for everything else that is text. A file goes to
the first layer that claims it, so a basic reader never takes a file from an adapter.

The scope `adapters` is older than the layers: it reads Python and Markdown (`CORE`), and goes on
doing so whatever adapters there are, so an index of that scope changes with no new language.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from itertools import chain

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.contract import FileReading, LanguageAdapter, Links, Project, check_adapter
from coderag.adapters.csharp.adapter import CSharpAdapter
from coderag.adapters.markdown import MarkdownAdapter
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.sections.adapter import SECTIONS
from coderag.adapters.typescript.adapter import BASIC_READING, TypeScriptAdapter

PYTHON = PythonAdapter()
MARKDOWN = MarkdownAdapter()
CORE: tuple[LanguageAdapter, ...] = (PYTHON, MARKDOWN)
TYPESCRIPT = TypeScriptAdapter()
CSHARP = CSharpAdapter()
ADAPTERS: tuple[LanguageAdapter, ...] = (*CORE, TYPESCRIPT, CSHARP)
# Where a reading keeps what the basic reader made of the same file (its notes), if it was asked.
BY_NAME = BASIC_READING
CONFIG = "config"  # the `adapter` of a reading that only holds the text of a configuration file
for _adapter in chain(ADAPTERS, BASIC, SECTIONS):
    check_adapter(_adapter)


class Layer(StrEnum):
    ADAPTER = "adapter"
    BASIC = "basic"
    SECTIONS = "sections"


_LAYERS: tuple[tuple[Layer, Sequence[LanguageAdapter]], ...] = (
    (Layer.ADAPTER, ADAPTERS),
    (Layer.BASIC, BASIC),
    (Layer.SECTIONS, SECTIONS),
)


def adapter_for(path: str) -> LanguageAdapter | None:
    """What reads a file in the scope `adapters`; None when it is not read there."""
    return next((adapter for adapter in CORE if adapter.claims(path)), None)


def reader_for(path: str) -> tuple[Layer, LanguageAdapter]:
    """What reads a file when every text file is read (the scope `all`)."""
    for layer, readers in _LAYERS:
        for reader in readers:
            if reader.claims(path):
                return layer, reader
    return Layer.SECTIONS, SECTIONS[-1]  # a file of secrets, which nothing should have asked for


def is_config(path: str) -> bool:
    """Whether an adapter needs the text of a file to link, whatever else is made of the file."""
    asked = (getattr(adapter, "configures", None) for adapter in ADAPTERS)
    return any(configures(path) for configures in asked if configures is not None)


def config_reading(path: str, source: bytes) -> FileReading:
    text = source.decode("utf-8-sig", errors="replace")
    return FileReading(path=path, adapter=CONFIG, chunks=(), notes={CONFIG: text})


def projects_of(readings: Sequence[FileReading]) -> list[tuple[LanguageAdapter, Project]]:
    """The project units of a repository, each with the adapter that links it. All the files of an
    adapter are one unit unless it says otherwise (`units`). Files read as sections hold no names to
    link."""
    configs: Mapping[str, str] = {
        reading.path: reading.notes[CONFIG] for reading in readings if reading.adapter == CONFIG
    }
    found: list[tuple[LanguageAdapter, Project]] = []
    for adapter in (*ADAPTERS, *BASIC):
        own = [reading for reading in readings if reading.adapter == adapter.name]
        divide = getattr(adapter, "units", None)
        if own and divide is not None:
            found += [(adapter, project) for project in divide(own, configs)]
        elif own:
            found.append((adapter, Project(own)))
    return found


def link_all(readings: Sequence[FileReading]) -> Links:
    """The links of every project unit of a repository, one after the other."""
    links = [adapter.link(project) for adapter, project in projects_of(readings)]
    return Links(
        imports=tuple(row for part in links for row in part.imports),
        references=tuple(reference for part in links for reference in part.references),
        facts=tuple(fact for part in links for fact in part.facts),
    )


def link_by_name(readings: Sequence[FileReading]) -> Links:
    """The links of the files whose reading also keeps what the basic reader made of them, as if
    their adapter did not exist."""
    kept = [reading.notes[BY_NAME] for reading in readings if BY_NAME in reading.notes]
    links = []
    for reader in BASIC:
        own = [reading for reading in kept if reading.adapter == reader.name]
        if own:
            links.append(reader.link(Project(own)))
    return Links(references=tuple(reference for part in links for reference in part.references))
