"""The adapter of TypeScript and JavaScript, `typescript` (S28).

The chunks of a file are exactly those of the basic reader (S26): they were good enough, and a chunk
that changes has to be embedded again. What the adapter adds is the rest of the contract: imports,
names that are tied to what they mean, functions that live in an object, and the facts of its
extractors. The reading of the basic reader is kept in the notes (`BASIC_READING`), so a context
can still follow the edges it would have had without the adapter (`CONTEXT_LINKS=names`).
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import PurePosixPath

from coderag.adapters.basic.adapter import BASIC, BasicAdapter
from coderag.adapters.basic.languages import SPECS, grammar_of
from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.adapters.records import Extracted, Fact, number_facts
from coderag.adapters.typescript import modules
from coderag.adapters.typescript.calls import AxiosExtractor, ClientExtractor, FetchExtractor
from coderag.adapters.typescript.link import NAME, link_project
from coderag.adapters.typescript.proxies import ViteExtractor
from coderag.adapters.typescript.react import ReactExtractor
from coderag.adapters.typescript.routes import NextExtractor, RouterExtractor
from coderag.adapters.typescript.sql import SqlExtractor
from coderag.adapters.typescript.syntax import ScriptFile
from coderag.chunking.model import Chunk

BASIC_READING = "basic"
_READERS: tuple[BasicAdapter, ...] = tuple(
    reader for reader in BASIC if reader.language in ("typescript", "javascript")
)


class TypeScriptAdapter:
    name = NAME
    # Goes up with that of the basic reader, which makes the chunks. 2: typed fields, tags;
    # 3: states, and what a name held before it is given a value again; 4: what changes at
    # another time, `openapi-fetch`, `typeof fetch`, placeholders, packages by name (S30)
    version = 5
    contract = "1.4"
    language = "typescript"
    grammars = ("tree-sitter-typescript", "tree-sitter-javascript")

    def __init__(self, extractors: Sequence[Extractor] | None = None) -> None:
        self.extractors: tuple[Extractor, ...] = (
            (
                ReactExtractor(),
                RouterExtractor(),
                NextExtractor(),
                ViteExtractor(),
                FetchExtractor(),
                AxiosExtractor(),
                ClientExtractor(),
                SqlExtractor(),
            )
            if extractors is None
            else tuple(extractors)
        )

    def claims(self, path: str) -> bool:
        return any(reader.claims(path) for reader in _READERS)

    def configures(self, path: str) -> bool:
        return modules.configures(path)

    def units(self, readings: Sequence[FileReading], configs: Mapping[str, str]) -> list[Project]:
        return modules.units(readings, configs)

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        reader = next(reader for reader in _READERS if reader.claims(path))
        basic = reader.parse(source, path, options)
        function = reader.spec.suffixes[PurePosixPath(path).suffix.lower()]
        grammar = grammar_of(SPECS.index(reader.spec), function)
        file = ScriptFile(source, path, grammar.language, basic)

        notes = {NAME: file.notes, BASIC_READING: replace(basic.reading, chunks=())}
        found: list[Extracted] = []
        for extractor in self.extractors:
            extraction = extractor.extract(file)
            found += extraction.facts
            if extraction.notes:
                notes[extractor.name] = extraction.notes
        found.sort(key=lambda item: item.fact.location.start_line)  # stable: each in its order
        facts = number_facts(
            replace(item.fact, owner=file.owner_at(item.unit or 0).id) for item in found
        )
        return FileReading(
            path=path,
            adapter=self.name,
            chunks=_with_facts(basic.reading.chunks, facts),
            symbols=file.symbols,
            imports=tuple(file.imports),
            references=file.references,
            facts=tuple(facts),
            notes=notes,
        )

    def link(self, project: Project) -> Links:
        return link_project(project, self.extractors)


def _with_facts(chunks: Sequence[Chunk], facts: Sequence[Fact]) -> tuple[Chunk, ...]:
    """A chunk carries the facts that begin on its lines."""
    made = []
    for chunk in chunks:
        lines = range(chunk.start_line, chunk.end_line + 1)
        here = tuple(fact for fact in facts if fact.location.start_line in lines)
        made.append(replace(chunk, facts=here) if here else chunk)
    return tuple(made)
