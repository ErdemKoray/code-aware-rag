"""The adapter of Markdown documentation, `markdown-sections` (S23, behind the contract since S25).

A document is its sections: chunks and nothing else. It defines no symbols, uses no names and holds
no facts, so there is nothing to link.
"""

from pathlib import PurePosixPath

from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.chunking.markdown import chunk_markdown

SUFFIXES: frozenset[str] = frozenset({".md"})


class MarkdownAdapter:
    name = "markdown-sections"
    version = 1
    contract = "1.0"
    language = "markdown"
    extractors: tuple[Extractor, ...] = ()

    def claims(self, path: str) -> bool:
        return PurePosixPath(path).suffix.lower() in SUFFIXES

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        chunks = chunk_markdown(source, path, options.max_chunk_bytes, options.root)
        return FileReading(path=path, adapter=self.name, chunks=chunks)

    def link(self, project: Project) -> Links:
        return Links()
