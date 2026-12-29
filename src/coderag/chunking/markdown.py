"""The chunks of a Markdown document: one per section, cut further only when too large (S23).

A chunk holds exactly the lines of the file it names, so a citation of it is a citation of the
file. A heading with no text of its own goes with the section that follows. A section larger than
the limit is cut between paragraphs; a fenced code block is kept whole unless it is too large by
itself. The front matter at the top is not part of any chunk.

Code that a page pulls in from another file (`{* ../../docs_src/app.py *}` of FastAPI, MkDocs
snippets, `literalinclude`) is not put into the text, which would break the line numbers. The
paths of those files are kept with the chunk (`Chunk.includes`), to tie documentation to code
later.
"""

import re
from pathlib import Path

from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id
from coderag.chunking.split import LineSplitter
from coderag.parsing.markdown import Section, fenced_lines, front_matter_end, sections, split_lines

_INCLUDES = (
    re.compile(r"\{\*\s*(?P<path>[^\s*}]+)[^\n]*?\*\}"),  # {* path hl[1] *}
    re.compile(r"\{!>?\s*(?P<path>[^!\s]+)\s*!\}"),  # {!path!}
    re.compile(r"""--8<--\s+["'](?P<path>[^"':]+)"""),  # --8<-- "path"
    re.compile(r"(?:\{literalinclude\}|literalinclude::|\{include\})\s+(?P<path>\S+)"),
)


class _Paragraphs(LineSplitter):
    """The splitter of code, with paragraphs and fenced blocks where code has syntax units."""

    def __init__(self, lines: list[str], fenced: set[int], max_bytes: int) -> None:
        super().__init__(None, [line.encode("utf-8") for line in lines], frozenset(), max_bytes)
        self._fenced = fenced

    def _atoms(self, first_line: int, last_line: int) -> list[tuple[int, int]]:
        atoms: list[tuple[int, int]] = []
        start: int | None = None
        for number in range(first_line, last_line + 1):
            if self._is_blank(number) and number not in self._fenced:
                if start is not None:
                    atoms.append((start, number - 1))
                    start = None
            elif start is None:
                start = number
        if start is not None:
            atoms.append((start, last_line))
        cut: list[tuple[int, int]] = []
        for first, last in atoms:
            if first == last or self._size(first, last) <= self._max_bytes:
                cut.append((first, last))
            else:
                cut += [(n, n) for n in range(first, last + 1) if not self._is_blank(n)]
        return cut


def included_files(text: str, path: str, root: Path | None) -> tuple[str, ...]:
    """The files of the repository a piece of a page pulls in, relative to the root, each once.

    An include is written relative to the folder the documentation is built from, so the folder of
    the page is tried first and then every folder above it, up to the root.
    """
    if root is None:
        return ()
    base = root.resolve()
    found: dict[str, None] = {}
    written = [match["path"] for pattern in _INCLUDES for match in pattern.finditer(text)]
    for name in written:
        folder = (base / path).parent
        while folder == base or folder.is_relative_to(base):
            candidate = (folder / name).resolve()
            if candidate.is_file() and candidate.is_relative_to(base):
                found[candidate.relative_to(base).as_posix()] = None
                break
            if folder == base:
                break
            folder = folder.parent
    return tuple(found)


def _ranges(lines: list[str], found: list[Section]) -> list[tuple[int, int, str | None]]:
    """(first line, last line, breadcrumb) of what becomes chunks, before cutting for size."""
    skipped = front_matter_end(lines)
    ranges: list[tuple[int, int, str | None]] = []
    waiting: int | None = None  # the first line of headings that have no text of their own
    for position, section in enumerate(found):
        first = max(section.start_line, skipped + 1)
        body = first + (section.heading.height if section.heading else 0)
        empty = not any(line.strip() for line in lines[body - 1 : section.end_line])
        if section.heading is not None and empty and position + 1 < len(found):
            waiting = waiting or first
            continue
        ranges.append((waiting or first, section.end_line, section.breadcrumb))
        waiting = None
    return ranges


def chunk_markdown(
    source: bytes, path: str, max_chunk_bytes: int, root: Path | None = None
) -> tuple[Chunk, ...]:
    """The chunks of one document, in source order."""
    text = source.decode("utf-8", errors="replace")
    lines = [line.rstrip("\r") for line in split_lines(text)]
    splitter = _Paragraphs(lines, fenced_lines(lines), max_chunk_bytes)
    chunks: list[Chunk] = []
    seen: dict[tuple[str | None, str], int] = {}
    for first, last, breadcrumb in _ranges(lines, sections("\n".join(lines))):
        if first > last:
            continue
        parts = splitter.split(first, last)
        for number, (start, end) in enumerate(parts, start=1):
            body = "\n".join(lines[start - 1 : end])
            key = (breadcrumb, body)
            seen[key] = seen.get(key, 0) + 1
            chunks.append(
                Chunk(
                    id=make_chunk_id(path, breadcrumb, ChunkKind.DOC_SECTION, body, seen[key]),
                    path=path,
                    kind=ChunkKind.DOC_SECTION,
                    qualname=breadcrumb,
                    start_line=start,
                    end_line=end,
                    text=body,
                    context=f"{path}\n{breadcrumb or ''}",
                    is_test=False,
                    has_error=False,
                    part=number,
                    part_count=len(parts),
                    includes=included_files(body, path, root),
                )
            )
    return tuple(chunks)
