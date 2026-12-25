import pytest
from index_helpers import APP, HELPERS, TESTS, chunks_of

from coderag.chunking.chunker import chunk_source
from coderag.embed.text import embedding_text
from coderag.embed.tokens import estimate_tokens
from coderag.graph.build import SourceFile
from coderag.index.manifest import entry_of
from coderag.index.plan import make_plan

FILES = {"app/main.py": APP, "app/helpers.py": HELPERS, "tests/test_main.py": TESTS}


def chunks_for(files: dict[str, bytes]):
    return chunks_of(
        [
            SourceFile(path, source, path.startswith("tests/"), chunk_source(source, path, 4_000))
            for path, source in files.items()
        ]
    )


def texts_of(chunks):
    return {chunk.id: embedding_text(chunk) for chunk in chunks}


def stored_of(chunks):
    """The manifest after a full index of these chunks."""
    return {chunk.id: entry_of(chunk, embedding_text(chunk)) for chunk in chunks}


def plan(files: dict[str, bytes], stored):
    chunks = chunks_for(files)
    return make_plan(chunks, texts_of(chunks), stored)


@pytest.fixture
def indexed():
    return stored_of(chunks_for(FILES))


def names(chunks):
    return sorted(c.qualname or "<module>" for c in chunks)


def test_with_nothing_stored_every_chunk_is_added():
    result = plan(FILES, {})

    wanted = len(chunks_for(FILES))
    assert (result.added, result.updated, result.unchanged, result.deleted) == (wanted, 0, 0, 0)
    assert len(result.embed) == wanted and result.moved == () and result.stale == ()
    assert result.files_added == 3 and result.files_changed == 0 and result.files_deleted == 0
    assert result.nothing_to_do is False


def test_with_everything_stored_there_is_nothing_to_do(indexed):
    result = plan(FILES, indexed)

    assert result.nothing_to_do
    assert result.unchanged == len(indexed) == result.wanted
    assert (result.added, result.updated, result.deleted) == (0, 0, 0)
    assert (result.files_added, result.files_changed, result.files_deleted) == (0, 0, 0)
    assert result.estimated_tokens == 0


def test_an_edited_function_is_one_update_and_nothing_else_is_embedded(indexed):
    edited = APP.replace(
        b'return os.listdir(".")[:limit]', b'return sorted(os.listdir("."))[:limit]'
    )

    result = plan({**FILES, "app/main.py": edited}, indexed)

    assert names(result.embed) == ["read_items"]
    assert (result.added, result.updated, result.deleted) == (0, 1, 0)
    assert len(result.stale) == 1  # the old id of the function
    assert result.moved == ()
    assert (result.files_added, result.files_changed, result.files_deleted) == (0, 1, 0)


def test_lines_added_above_other_chunks_only_move_them(indexed):
    edited = b"\n\n\n" + APP  # blank lines in front: no chunk has a new text

    result = plan({**FILES, "app/main.py": edited}, indexed)

    # every chunk of the file shifts three lines; none has a new text
    assert names(result.embed) == []
    assert result.stale == ()
    assert "Router.mount" in names(result.moved) and result.unchanged >= 1
    assert result.estimated_tokens == 0 and not result.nothing_to_do
    assert result.files_changed == 1


def test_a_new_method_adds_it_and_updates_the_class_header(indexed):
    edited = APP + b"\n    def remove(self, path: str):\n        return None\n"

    result = plan({**FILES, "app/main.py": edited}, indexed)

    assert "Router.remove" in names(result.embed)
    assert result.added == 1 and result.updated >= 1  # the header lists the methods
    header = next(c for c in result.embed if c.kind.value == "class_header")
    assert header.qualname == "Router"
    assert result.stale == ()


def test_a_removed_function_is_a_deletion(indexed):
    edited = HELPERS.replace(b"def shout(text: str) -> str:\n    return text.upper()\n", b"")

    result = plan({**FILES, "app/helpers.py": edited}, indexed)

    assert result.deleted >= 1 and len(result.stale) == result.deleted
    assert result.added == 0


def test_a_removed_file_deletes_all_its_chunks(indexed):
    files = {k: v for k, v in FILES.items() if k != "tests/test_main.py"}

    result = plan(files, indexed)

    gone = [e.chunk_id for e in indexed.values() if e.path == "tests/test_main.py"]
    assert sorted(result.stale) == sorted(gone) and result.deleted == len(gone)
    assert result.files_deleted == 1 and result.files_changed == 0
    assert result.embed == () and result.moved == ()


def test_a_new_file_is_added(indexed):
    result = plan({**FILES, "app/new.py": b"def fresh():\n    return 1\n"}, indexed)

    assert result.files_added == 1 and result.added >= 1 and result.updated == 0
    assert all(c.path == "app/new.py" for c in result.embed)


def test_the_estimate_counts_only_what_is_embedded(indexed):
    edited = APP.replace(b"[:limit]", b"[:limit + 1]")
    chunks = chunks_for({**FILES, "app/main.py": edited})
    texts = texts_of(chunks)

    result = make_plan(chunks, texts, indexed)

    assert result.estimated_tokens == sum(estimate_tokens(texts[c.id]) for c in result.embed) > 0


def test_the_plan_has_the_row_of_every_wanted_chunk(indexed):
    chunks = chunks_for(FILES)

    result = make_plan(chunks, texts_of(chunks), indexed)

    assert dict(result.entries) == indexed


def test_a_chunk_stored_with_other_lines_is_moved_not_embedded(indexed):
    chunk = chunks_for(FILES)[1]
    from dataclasses import replace

    old = dict(indexed)
    old[chunk.id] = replace(old[chunk.id], start_line=900, end_line=910, text_hash="x" * 16)

    result = plan(FILES, old)

    assert [c.id for c in result.moved] == [chunk.id] and result.embed == ()
