"""The readers of files that are not code: `yaml-sections`, `json-sections`, `sql-statements`,
`dockerfile-stages` and, for any other text, `text-blocks` (S26).

They make chunks of the kind `section` and nothing else. The chunks go into a collection of their
own (`service.repository`), so they never change how code is ranked.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

from coderag.adapters.contract import Extractor, FileReading, Links, Project, ReadOptions
from coderag.adapters.sections.cuts import (
    Cut,
    Lines,
    Section,
    dockerfile_sections,
    json_sections,
    sql_sections,
    whole,
    yaml_sections,
)
from coderag.chunking.markdown import Paragraphs
from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.languages import is_dockerfile
from coderag.redact import is_secret_file
from coderag.scan import is_test_path


def _ends_with(*suffixes: str) -> Callable[[str], bool]:
    return lambda path: PurePosixPath(path).suffix.lower() in suffixes


@dataclass(frozen=True, slots=True)
class SectionAdapter:
    name: str
    language: str
    claims: Callable[[str], bool]
    cut: Cut
    grammars: tuple[str, ...] = ()
    version: int = 1
    contract: str = "1.1"
    extractors: tuple[Extractor, ...] = ()

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        limit = options.max_chunk_bytes
        lines = Lines(source)
        sections = self.cut(lines, limit)
        if sections is None:
            sections = [Section(1, len(lines))]
        return FileReading(
            path=path, adapter=self.name, chunks=_chunks(source, path, sections, limit)
        )

    def link(self, project: Project) -> Links:
        return Links()


def _chunks(source: bytes, path: str, sections: list[Section], limit: int) -> tuple[Chunk, ...]:
    text = source.decode("utf-8", errors="replace")
    lines = [line.rstrip("\r") for line in text.split("\n")]
    splitter = Paragraphs(lines, set(), limit)
    chunks: list[Chunk] = []
    seen: dict[tuple[str | None, str], int] = {}
    for section in sections:
        parts = splitter.split(section.first, section.last)
        for number, (first, last) in enumerate(parts, start=1):
            body = "\n".join(lines[first - 1 : last])
            key = (section.name, body)
            seen[key] = seen.get(key, 0) + 1
            chunks.append(
                Chunk(
                    id=make_chunk_id(path, section.name, ChunkKind.SECTION, body, seen[key]),
                    path=path,
                    kind=ChunkKind.SECTION,
                    qualname=section.name,
                    start_line=first,
                    end_line=last,
                    text=body,
                    context=f"{path}\n{section.name or ''}",
                    is_test=is_test_path(path),
                    has_error=False,
                    part=number,
                    part_count=len(parts),
                )
            )
    return tuple(chunks)


SECTIONS: tuple[SectionAdapter, ...] = (
    SectionAdapter(
        "yaml-sections",
        "yaml",
        _ends_with(".yaml", ".yml"),
        yaml_sections,
        ("tree-sitter-yaml",),
    ),
    SectionAdapter(
        "json-sections",
        "json",
        _ends_with(".json", ".jsonc", ".json5", ".webmanifest"),
        json_sections,
        ("tree-sitter-json",),
    ),
    SectionAdapter("sql-statements", "sql", _ends_with(".sql", ".ddl"), sql_sections),
    SectionAdapter("dockerfile-stages", "dockerfile", is_dockerfile, dockerfile_sections),
    SectionAdapter("text-blocks", "text", lambda path: not is_secret_file(path), whole),
)
