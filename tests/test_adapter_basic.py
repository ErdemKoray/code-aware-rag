"""The two adapters without symbols: the documentation, and the least a reader can be."""

from adapter_contract import AdapterContract

from coderag.adapters.contract import FileReading, Links, Project, ReadOptions
from coderag.adapters.markdown import MarkdownAdapter
from coderag.chunking.markdown import _Paragraphs
from coderag.chunking.model import Chunk, ChunkKind, make_chunk_id

LONG = "\n".join(f"Paragraph {n} says something about the topic.\n" for n in range(12))


class TestMarkdown(AdapterContract):
    make = MarkdownAdapter
    files = {
        "README.md": f"# Title\n\nIntro.\n\n## Install\n\n{LONG}\n```bash\n# no heading\n```\n",
        "docs/guide.md": "---\ntitle: Guide\n---\n\n# Guide\n\nText.\n\n## No text\n\n### Under\n",
        "docs/same.md": "# A\n\nSame.\n\n# A\n\nSame.\n",
    }

    def left_out(self, source: str) -> set[int]:
        return {1, 2, 3} if source.startswith("---\n") else set()


class PlainReader:
    """What a language without an adapter gets at least: blocks of lines, and nothing else. The
    universal core of S26 takes this place."""

    name = "plain-lines"
    version = 1
    contract = "1.0"
    language = "other"
    extractors = ()

    def claims(self, path: str) -> bool:
        return path.endswith(".zig")

    def read(self, source: bytes, path: str, options: ReadOptions) -> FileReading:
        lines = source.decode("utf-8", errors="replace").split("\n")
        parts = _Paragraphs(lines, set(), options.max_chunk_bytes).split(1, len(lines))
        chunks, seen = [], {}
        for number, (first, last) in enumerate(parts, start=1):
            text = "\n".join(lines[first - 1 : last])
            seen[text] = seen.get(text, 0) + 1
            chunks.append(
                Chunk(
                    id=make_chunk_id(path, None, ChunkKind.MODULE, text, seen[text]),
                    path=path,
                    kind=ChunkKind.MODULE,
                    qualname=None,
                    start_line=first,
                    end_line=last,
                    text=text,
                    context=path,
                    is_test=False,
                    has_error=False,
                    part=number,
                    part_count=len(parts),
                )
            )
        return FileReading(path=path, adapter=self.name, chunks=tuple(chunks))

    def link(self, project: Project) -> Links:
        return Links()


class TestPlainReader(AdapterContract):
    make = PlainReader
    files = {
        "src/main.zig": "\n".join(f"pub fn f{n}() void {{\n    g({n});\n}}\n" for n in range(20)),
        "src/one.zig": "const std = 1;\n",
    }
