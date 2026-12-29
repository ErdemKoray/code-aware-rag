from coderag.parsing.markdown import headings, sections, split_lines

DOC = """\
---
title: not a heading
---
Intro line.

# Deploy { #deploy }

```bash
# a comment, not a heading
```

## Docker ##

Text.

~~~~
```
# still inside the outer fence
~~~~

Setext Title
------------

More.
"""


def test_headings_skip_front_matter_and_fenced_code() -> None:
    found = headings(split_lines(DOC))
    assert [(h.level, h.title, h.line) for h in found] == [
        (1, "Deploy", 6),
        (2, "Docker", 12),
        (2, "Setext Title", 21),
    ]
    assert found[0].raw == "Deploy { #deploy }"
    assert found[2].height == 2


def test_sections_cover_every_line_and_keep_their_parents() -> None:
    found = sections(DOC)
    assert [(s.breadcrumb, s.start_line) for s in found] == [
        (None, 1),
        ("Deploy", 6),
        ("Deploy > Docker", 12),
        ("Deploy > Setext Title", 21),
    ]
    assert found[0].end_line == 5
    for before, after in zip(found, found[1:], strict=False):
        assert after.start_line == before.end_line + 1
    assert found[-1].end_line == len(split_lines(DOC))


def test_a_list_item_or_a_table_above_a_line_is_not_a_setext_heading() -> None:
    assert headings(split_lines("- item\n---\n")) == []
    assert headings(split_lines("| a |\n---\n")) == []
    assert headings(split_lines("first\nsecond\n---\n")) == []


def test_a_document_without_headings_is_one_section() -> None:
    (only,) = sections("just text\nmore\n")
    assert only.heading is None and only.breadcrumb is None
    assert (only.start_line, only.end_line) == (1, 3)


def test_crlf_lines_are_read() -> None:
    (only,) = [s for s in sections("# Title\r\n\r\ntext\r\n") if s.heading]
    assert only.heading is not None and only.heading.title == "Title"
