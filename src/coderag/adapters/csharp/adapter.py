"""The adapter of C#, `csharp` (S29).

As with TypeScript (S28), the chunks of a file are exactly those of the basic reader, so nothing has
to be embedded again, and the reading of the basic reader is kept in the notes for contexts that
follow names alone (`CONTEXT_LINKS=names`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from coderag.adapters.basic.adapter import BASIC
from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.adapters.csharp import projects
from coderag.adapters.csharp.efcore import DataExtractor
from coderag.adapters.csharp.endpoints import EndpointsExtractor
from coderag.adapters.csharp.link import NAME, link_project
from coderag.adapters.csharp.services import ServicesExtractor
from coderag.adapters.csharp.syntax import CSharpFile
from coderag.adapters.records import number_facts
from coderag.adapters.typescript.adapter import BASIC_READING

_READER = next(reader for reader in BASIC if reader.language == "csharp")


class CSharpAdapter:
    name = NAME
    version = 1  # goes up with that of the basic reader, which makes the chunks
    contract = "1.3"
    language = "csharp"
    grammars = _READER.grammars

    def __init__(self, extractors: Sequence[Extractor] | None = None) -> None:
        # The container first: the other two ask the linker what it holds.
        self.extractors: tuple[Extractor, ...] = (
            (ServicesExtractor(), EndpointsExtractor(), DataExtractor())
            if extractors is None
            else tuple(extractors)
        )

    def claims(self, path: str) -> bool:
        return _READER.claims(path)

    def configures(self, path: str) -> bool:
        return projects.configures(path)

    def units(self, readings: Sequence[FileReading], configs: Mapping[str, str]) -> list[Project]:
        return projects.units(readings, configs)

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        basic = _READER.parse(source, path, options)
        file = CSharpFile(path, basic)
        notes = {NAME: file.notes, BASIC_READING: replace(basic.reading, chunks=())}
        found = [one for extractor in self.extractors for one in extractor.extract(file).facts]
        found.sort(key=lambda item: item.fact.location.start_line)
        facts = number_facts(
            replace(one.fact, owner=file.owner(one.fact.location.start_line).id) for one in found
        )
        chunks = tuple(
            replace(
                chunk,
                facts=tuple(
                    fact
                    for fact in facts
                    if chunk.start_line <= fact.location.start_line <= chunk.end_line
                ),
            )
            for chunk in basic.reading.chunks
        )
        return FileReading(
            path=path,
            adapter=self.name,
            chunks=chunks,
            symbols=file.symbols,
            references=basic.reading.references,
            facts=tuple(facts),
            notes=notes,
        )

    def link(self, project: Project) -> Links:
        return link_project(project, self.extractors)
