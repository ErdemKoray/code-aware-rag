"""The adapters there are: which one reads a file, and the linking of what they read (S25)."""

from collections.abc import Sequence

from coderag.adapters.contract import FileReading, LanguageAdapter, Links, Project, check_adapter
from coderag.adapters.markdown import MarkdownAdapter
from coderag.adapters.python.adapter import PythonAdapter

PYTHON = PythonAdapter()
MARKDOWN = MarkdownAdapter()
ADAPTERS: tuple[LanguageAdapter, ...] = (PYTHON, MARKDOWN)
for _adapter in ADAPTERS:
    check_adapter(_adapter)


def adapter_for(path: str) -> LanguageAdapter | None:
    """The adapter that reads a file; None when no language of theirs is written in it."""
    return next((adapter for adapter in ADAPTERS if adapter.claims(path)), None)


def projects_of(readings: Sequence[FileReading]) -> list[tuple[LanguageAdapter, Project]]:
    """The project units of a repository, each with the adapter that links it. Today all the files
    of an adapter are one unit, whatever manifests there are. Files read by none of the adapters
    hold no names to link."""
    units = []
    for adapter in ADAPTERS:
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
