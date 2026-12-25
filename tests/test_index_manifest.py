import sqlite3
from dataclasses import replace

import pytest
from index_helpers import APP, chunks_of, source_files

from coderag.chunking.chunker import chunk_source
from coderag.embed.text import embedding_text
from coderag.graph.build import SourceFile
from coderag.index.manifest import (
    SCHEMA_VERSION,
    Manifest,
    ManifestError,
    embed_hash_of,
    entry_of,
)
from coderag.index.store import point_id, text_hash


@pytest.fixture
def chunks():
    return chunks_of(source_files())


@pytest.fixture
def entries(chunks):
    return [entry_of(chunk, embedding_text(chunk)) for chunk in chunks]


@pytest.fixture
def manifest(tmp_path) -> Manifest:
    manifest = Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 8)
    yield manifest
    manifest.close()


def chunks_of_source(source: bytes):
    return chunks_of(
        [SourceFile("app/main.py", source, False, chunk_source(source, "app/main.py", 4_000))]
    )


# --- the entries -------------------------------------------------------------------------------


def test_an_entry_says_where_the_chunk_is_and_what_it_was_made_from(chunks):
    chunk = next(c for c in chunks if c.qualname == "Router.include")
    text = embedding_text(chunk)

    entry = entry_of(chunk, text)

    assert (entry.chunk_id, entry.point_id) == (chunk.id, point_id(chunk.id))
    assert (entry.path, entry.qualname, entry.kind, entry.part) == (
        "app/main.py",
        "Router.include",
        "method",
        1,
    )
    assert (entry.start_line, entry.end_line, entry.is_test) == (
        chunk.start_line,
        chunk.end_line,
        False,
    )
    assert entry.content_hash == text_hash(chunk.text)
    assert entry.text_hash == text_hash(text)
    assert entry.embed_hash == embed_hash_of(text)
    assert entry.key == ("app/main.py", "Router.include", "method", 1)


def test_moving_a_chunk_to_other_lines_changes_the_text_hash_but_not_the_embed_hash():
    before = {c.id: c for c in chunks_of_source(APP)}
    after = {c.id: c for c in chunks_of_source(b"# a new first line\n" + APP)}
    moved = [cid for cid in before if cid in after and before[cid].qualname == "read_items"]
    assert moved, "a function that only moves keeps its chunk id"

    old, new = (
        entry_of(before[moved[0]], embedding_text(before[moved[0]])),
        entry_of(after[moved[0]], embedding_text(after[moved[0]])),
    )

    assert old.start_line != new.start_line
    assert old.text_hash != new.text_hash
    assert old.embed_hash == new.embed_hash
    assert old.content_hash == new.content_hash


def test_a_change_of_the_class_context_changes_the_embed_hash_of_the_chunk_id_that_stays():
    before = {c.id: c for c in chunks_of_source(APP)}
    after = {
        c.id: c for c in chunks_of_source(APP.replace(b"class Router:", b"class Router(Base):"))
    }
    same_id = [cid for cid in before if cid in after and before[cid].qualname == "Router.mount"]
    assert same_id, "the text of the method is the same, so its id is"

    old = entry_of(before[same_id[0]], embedding_text(before[same_id[0]]))
    new = entry_of(after[same_id[0]], embedding_text(after[same_id[0]]))

    assert old.chunk_id == new.chunk_id and old.content_hash == new.content_hash
    assert old.embed_hash != new.embed_hash


# --- the file ----------------------------------------------------------------------------------


def test_rows_are_kept_and_read_back(manifest, entries):
    manifest.put(entries)

    assert manifest.count() == len(entries)
    assert manifest.entries() == {e.chunk_id: e for e in entries}
    assert manifest.paths() == {"app/main.py", "app/helpers.py", "tests/test_main.py"}


def test_rows_survive_closing_and_opening_again(tmp_path, entries):
    path = tmp_path / "m.sqlite"
    first = Manifest.open(path, "coll", "model-a", 8)
    first.put(entries)
    first.set_meta(revision="repo@abc")
    first.close()

    again = Manifest.open(path, "coll", "model-a", 8)

    assert again.count() == len(entries) and again.get_meta("revision") == "repo@abc"
    again.close()


def test_putting_a_chunk_again_replaces_its_row(manifest, entries):
    manifest.put(entries)
    changed = replace(entries[0], embed_hash="0" * 16)

    manifest.put([changed])

    assert manifest.count() == len(entries)
    assert manifest.entries()[changed.chunk_id].embed_hash == "0" * 16


def test_rows_are_removed_by_chunk_id(manifest, entries):
    manifest.put(entries)

    manifest.remove([entries[0].chunk_id, "not-there"])

    assert manifest.count() == len(entries) - 1
    assert entries[0].chunk_id not in manifest.entries()


def test_clear_empties_the_manifest(manifest, entries):
    manifest.put(entries)

    manifest.clear()

    assert manifest.count() == 0


def test_an_in_memory_manifest_is_not_kept(entries):
    first = Manifest.open(":memory:", "coll")
    first.put(entries)
    first.close()

    assert Manifest.open(":memory:", "coll").count() == 0


# --- one collection, one model ----------------------------------------------------------------


def test_a_manifest_of_another_collection_is_refused(tmp_path):
    Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 8).close()

    with pytest.raises(ManifestError, match="belongs to collection 'coll'"):
        Manifest.open(tmp_path / "m.sqlite", "other", "model-a", 8)


def test_a_manifest_of_another_model_or_vector_size_is_refused(tmp_path):
    Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 8).close()

    with pytest.raises(ManifestError, match="model-a.*--recreate"):
        Manifest.open(tmp_path / "m.sqlite", "coll", "model-b", 8)
    with pytest.raises(ManifestError, match="8 numbers.*--recreate"):
        Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 16)


def test_reading_without_a_model_skips_those_checks(tmp_path):
    Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 8).close()

    Manifest.open(tmp_path / "m.sqlite", "coll", create=False).close()


def test_a_manifest_made_without_a_model_takes_the_first_one(tmp_path):
    Manifest.open(tmp_path / "m.sqlite", "coll").close()
    Manifest.open(tmp_path / "m.sqlite", "coll", "model-a", 8).close()

    with pytest.raises(ManifestError):
        Manifest.open(tmp_path / "m.sqlite", "coll", "model-b", 8)


def test_a_missing_file_is_not_made_when_only_reading(tmp_path):
    with pytest.raises(FileNotFoundError):
        Manifest.open(tmp_path / "none.sqlite", "coll", create=False)

    assert not (tmp_path / "none.sqlite").exists()


def test_another_schema_version_is_refused(tmp_path):
    path = tmp_path / "m.sqlite"
    Manifest.open(path, "coll").close()
    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION + 1),)
        )

    with pytest.raises(ManifestError, match="schema version"):
        Manifest.open(path, "coll")
