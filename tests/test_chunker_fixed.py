import pytest

from coderag.chunking.fixed import fixed_chunks
from coderag.chunking.model import ChunkKind
from coderag.embed.text import embedding_text
from coderag.embed.tokens import estimate_tokens

SOURCE = "\n".join(f"value_{n} = compute(value_{n - 1}, {n})" for n in range(1, 101)).encode()


def lines_of(chunk) -> range:
    return range(chunk.start_line, chunk.end_line + 1)


def test_the_pieces_cover_every_line_once_within_the_size():
    chunks = fixed_chunks(SOURCE, "app/values.py", target_tokens=60)

    assert len(chunks) > 3
    assert [n for c in chunks for n in lines_of(c)] == list(range(1, 101))
    assert all(estimate_tokens(c.text) <= 60 for c in chunks)
    assert "\n".join(c.text for c in chunks).encode() == SOURCE


def test_a_piece_is_cut_only_when_the_next_line_would_not_fit():
    chunks = fixed_chunks(SOURCE, "app/values.py", target_tokens=60)

    for chunk, after in zip(chunks, chunks[1:], strict=False):
        first_line = after.text.split("\n")[0]
        assert estimate_tokens(f"{chunk.text}\n{first_line}") > 60


def test_it_cuts_through_a_function():
    body = "\n".join(f"    total += items[{n}].price" for n in range(40))
    chunks = fixed_chunks(f"def total_of(items):\n{body}\n".encode(), "a.py", target_tokens=50)

    assert len(chunks) > 1
    assert chunks[0].text.startswith("def total_of") and "def " not in chunks[1].text


def test_blank_edges_are_dropped_and_blank_files_give_nothing():
    chunks = fixed_chunks(b"\n\nx = 1\n\n\n", "a.py")

    assert [(c.start_line, c.end_line, c.text) for c in chunks] == [(3, 3, "x = 1")]
    assert fixed_chunks(b"", "a.py") == () and fixed_chunks(b"\n\n", "a.py") == ()


def test_a_line_longer_than_the_target_is_a_piece_of_its_own():
    source = b"a = 1\nb = [" + b"12345, " * 100 + b"]\nc = 3"

    chunks = fixed_chunks(source, "a.py", target_tokens=20)

    assert [(c.start_line, c.end_line) for c in chunks] == [(1, 1), (2, 2), (3, 3)]


def test_a_chunk_knows_only_its_place_and_text():
    (chunk,) = fixed_chunks(b"import os\nos.getcwd()", "tests/test_a.py")

    assert chunk.kind is ChunkKind.MODULE and chunk.qualname is None
    assert chunk.is_test and chunk.imports == () and chunk.calls == ()
    assert embedding_text(chunk) == "# tests/test_a.py [module] L1-2\nimport os\nos.getcwd()"


def test_equal_pieces_get_different_ids():
    chunks = fixed_chunks(b"x = call(1, 2, 3, 4)\n" * 4, "a.py", target_tokens=10)

    assert len({c.id for c in chunks}) == len(chunks) > 1


def test_the_target_must_be_positive():
    with pytest.raises(ValueError, match="target_tokens"):
        fixed_chunks(b"x = 1", "a.py", target_tokens=0)
