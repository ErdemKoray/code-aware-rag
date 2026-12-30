"""The readers there are: which one reads a file, and the linking of what they read (S25).

Three layers (S26): the adapters, which know their language; the basic readers, for code in a
language that has no adapter; the section readers, for everything else that is text. A file goes to
the first layer that claims it, so a basic reader never takes a file from an adapter.
"""

from collections.abc import Sequence
from enum import StrEnum
from itertools import chain

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.contract import FileReading, LanguageAdapter, Links, Project, check_adapter
from coderag.adapters.markdown import MarkdownAdapter
from coderag.adapters.python.adapter import PythonAdapter
from coderag.adapters.sections.adapter import SECTIONS

PYTHON = PythonAdapter()
MARKDOWN = MarkdownAdapter()
ADAPTERS: tuple[LanguageAdapter, ...] = (PYTHON, MARKDOWN)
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
    """The adapter that reads a file; None when no language of theirs is written in it."""
    return next((adapter for adapter in ADAPTERS if adapter.claims(path)), None)


def reader_for(path: str) -> tuple[Layer, LanguageAdapter]:
    """What reads a file when every text file is read (the scope `all`)."""
    for layer, readers in _LAYERS:
        for reader in readers:
            if reader.claims(path):
                return layer, reader
    return Layer.SECTIONS, SECTIONS[-1]  # a file of secrets, which nothing should have asked for


def projects_of(readings: Sequence[FileReading]) -> list[tuple[LanguageAdapter, Project]]:
    """The project units of a repository, each with the adapter that links it. Today all the files
    of an adapter are one unit, whatever manifests there are. Files read as sections hold no names
    to link."""
    units = []
    for adapter in (*ADAPTERS, *BASIC):
        own = [reading for reading in readings if reading.adapter == adapter.name]
        if own:
            units.append((adapter, Project(own)))
    return units


def link_all(readings: Sequence[FileReading]) -> Links:
    """The links of every project unit of a repository, one after the other."""
    links = [adapter.link(project) for adapter, project in projects_of(readings)]
    return Links(
        imports=tuple(row for part in links for row in part.imports),
        references=tuple(reference for part in links for reference in part.references),
        facts=tuple(fact for part in links for fact in part.facts),
    )
