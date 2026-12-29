from pathlib import Path

from coderag.chunking.markdown import chunk_markdown, included_files
from coderag.chunking.model import ChunkKind
from coderag.index.store import payload_for

PAGE = b"""---
hide: [toc]
---
Before any heading.

# Guide

## Install { #install }

Run it.

{* ../../docs_src/app.py hl[1] *}

## Use

```python
# not a heading

x = 1
```
"""


def test_one_chunk_per_section_with_the_lines_of_the_file() -> None:
    chunks = chunk_markdown(PAGE, "docs/en/docs/guide.md", 4_000)

    assert [(c.qualname, c.start_line, c.end_line) for c in chunks] == [
        (None, 4, 4),  # the front matter is left out
        ("Guide > Install", 6, 12),  # a heading with no text goes with the next section
        ("Guide > Use", 14, 20),
    ]
    lines = PAGE.decode().split("\n")
    for chunk in chunks:
        assert chunk.kind is ChunkKind.DOC_SECTION
        assert chunk.text == "\n".join(lines[chunk.start_line - 1 : chunk.end_line])


def test_the_ids_do_not_depend_on_line_numbers() -> None:
    moved = chunk_markdown(b"# A\n\ntext\n", "a.md", 4_000)
    later = chunk_markdown(b"\n\n# A\n\ntext\n", "a.md", 4_000)

    assert moved[0].id == later[-1].id and later[-1].start_line == 3


def test_a_large_section_is_cut_between_paragraphs_and_keeps_a_fence_whole() -> None:
    page = b"# T\n\n" + b"word " * 20 + b"\n\n```\n" + b"line\n\nline\n" + b"```\n\ntail\n"

    chunks = chunk_markdown(page, "a.md", 110)

    assert [(c.part, c.part_count) for c in chunks] == [(1, 2), (2, 2)]
    assert chunks[1].text.startswith("```") and "line\n\nline" in chunks[1].text
    assert all(c.size_bytes <= 110 for c in chunks)


def test_windows_line_ends_are_not_part_of_the_text() -> None:
    (chunk,) = chunk_markdown(b"# A\r\n\r\ntext\r\n", "a.md", 4_000)

    assert chunk.text == "# A\n\ntext" and (chunk.start_line, chunk.end_line) == (1, 3)


def test_included_files_are_recorded_but_not_put_into_the_text(tmp_path: Path) -> None:
    (tmp_path / "docs_src").mkdir()
    (tmp_path / "docs_src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    page = "docs/en/docs/guide.md"
    (tmp_path / page).parent.mkdir(parents=True)
    (tmp_path / page).write_bytes(PAGE)

    chunks = chunk_markdown(PAGE, page, 4_000, root=tmp_path)

    assert [c.includes for c in chunks] == [(), ("docs_src/app.py",), ()]
    assert "x = 1" not in chunks[1].text
    payload = payload_for(chunks[1], "embedded", "model")
    assert payload["includes"] == ["docs_src/app.py"] and payload["language"] == "markdown"


def test_an_include_that_leaves_the_repository_is_not_recorded(tmp_path: Path) -> None:
    (tmp_path / "secret.py").write_text("", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()

    assert included_files("{!../secret.py!}", "a.md", root) == ()
