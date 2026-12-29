import uuid
import warnings
from collections.abc import Iterator
from unittest import mock

import pytest
from index_helpers import chunks_of, source_files, texts_of
from qdrant_client import QdrantClient, models

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.index.store import (
    VECTOR_NAME,
    ChunkStore,
    IndexMismatchError,
    client_options,
    connect,
    embed_hash_of,
    point_id,
    text_hash,
)

DIM = 8
MODEL = "fake-embedder"


@pytest.fixture
def client(tmp_path) -> Iterator[QdrantClient]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


@pytest.fixture
def store(client) -> ChunkStore:
    store = ChunkStore(client, "chunks", DIM, MODEL)
    store.ensure()
    return store


@pytest.fixture
def chunks():
    return chunks_of(source_files())


def filled(store: ChunkStore, chunks) -> FakeEmbedder:
    embedder = FakeEmbedder(dim=DIM, model=MODEL)
    texts = texts_of(chunks)
    store.upsert(chunks, texts, embedder.embed_documents(texts))
    return embedder


# --- point ids -------------------------------------------------------------------------------


def test_a_point_id_is_a_uuid_that_depends_only_on_the_chunk_id():
    first = point_id("0123456789abcdef")

    assert str(uuid.UUID(first)) == first
    assert point_id("0123456789abcdef") == first
    assert point_id("0123456789abcdef-2") != first
    assert point_id("fedcba9876543210") != first


def test_a_point_id_does_not_change_between_versions_of_the_program():
    # Recorded: a change would orphan every stored point.
    assert point_id("0123456789abcdef") == "3439e7c7-61b3-5d29-8205-bfee1c529919"


def test_the_text_fingerprint_follows_the_text():
    assert text_hash("a") == text_hash("a")
    assert text_hash("a") != text_hash("b")
    assert len(text_hash("a")) == 16


# --- the collection --------------------------------------------------------------------------


def test_the_collection_has_one_named_cosine_vector_of_the_embedder_size(client, store):
    vectors = client.get_collection("chunks").config.params.vectors

    assert set(vectors) == {VECTOR_NAME}
    assert vectors[VECTOR_NAME].size == DIM
    assert vectors[VECTOR_NAME].distance == models.Distance.COSINE


def test_ensure_creates_once_and_keeps_what_is_there(client, store, chunks):
    filled(store, chunks)

    assert store.ensure() is False
    assert store.count() == len(chunks)


def test_the_filters_get_a_payload_index_on_file_path_kind_and_is_test(client, tmp_path):
    with mock.patch.object(client, "create_payload_index") as create:
        ChunkStore(client, "other", DIM, MODEL).ensure()

    assert [(c.args[1], c.args[2]) for c in create.call_args_list] == [
        ("file_path", models.PayloadSchemaType.KEYWORD),
        ("kind", models.PayloadSchemaType.KEYWORD),
        ("is_test", models.PayloadSchemaType.BOOL),
    ]


def test_local_mode_does_not_warn_about_payload_indexes(client):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ChunkStore(client, "quiet", DIM, MODEL).ensure()


def test_a_collection_of_another_vector_size_is_an_error(client, store):
    with pytest.raises(IndexMismatchError, match=rf"{DIM}.*--recreate"):
        ChunkStore(client, "chunks", DIM * 2, MODEL).ensure()


def test_recreate_drops_what_was_stored_and_may_change_the_size(client, store, chunks):
    filled(store, chunks)

    assert ChunkStore(client, "chunks", DIM * 2, MODEL).ensure(recreate=True) is True

    assert client.get_collection("chunks").config.params.vectors[VECTOR_NAME].size == DIM * 2
    assert ChunkStore(client, "chunks", DIM * 2, MODEL).count() == 0


# --- the points ------------------------------------------------------------------------------


def test_every_chunk_becomes_one_point_with_the_payload(client, store, chunks):
    filled(store, chunks)
    record = client.retrieve("chunks", [point_id(chunks[1].id)], with_payload=True)[0]
    chunk = chunks[1]

    assert store.count() == len(chunks)
    assert record.payload == {
        "chunk_id": chunk.id,
        "file_path": chunk.path,
        "qualified_name": chunk.qualname,
        "kind": chunk.kind.value,
        "start_line": chunk.start_line,
        "end_line": chunk.end_line,
        "is_test": chunk.is_test,
        "part": chunk.part,
        "part_count": chunk.part_count,
        "text": chunk.text,
        "text_hash": text_hash(texts_of([chunk])[0]),
        "embedding_model": MODEL,
        "embed_hash": embed_hash_of(texts_of([chunk])[0]),
    }


def test_the_same_chunk_is_one_point_however_often_it_is_stored(store, chunks):
    filled(store, chunks)
    filled(store, chunks)

    assert store.count() == len(chunks)


def test_existing_says_what_is_stored_by_point_id_and_fingerprint(store, chunks):
    filled(store, chunks)

    assert store.existing() == {
        point_id(c.id): text_hash(t) for c, t in zip(chunks, texts_of(chunks), strict=True)
    }


def test_existing_is_empty_for_an_empty_collection(store):
    assert store.existing() == {}


def test_existing_reads_more_points_than_one_page(client, store, chunks):
    filled(store, chunks)
    points = [
        models.PointStruct(
            id=str(uuid.uuid4()),
            vector={VECTOR_NAME: [0.1] * DIM},
            payload={"text_hash": "x", "embedding_model": MODEL},
        )
        for _ in range(2_100)
    ]
    client.upsert("chunks", points=points)

    assert len(store.existing()) == len(chunks) + 2_100


def test_points_of_another_model_are_an_error(client, store, chunks):
    filled(store, chunks)

    with pytest.raises(IndexMismatchError, match=r"fake-embedder.*other-model.*--recreate"):
        ChunkStore(client, "chunks", DIM, "other-model").existing()


def test_upsert_needs_as_many_texts_and_vectors_as_chunks(store, chunks):
    with pytest.raises(ValueError, match="as many"):
        store.upsert(chunks, texts_of(chunks)[:-1], [[0.0] * DIM] * len(chunks))


def test_delete_removes_only_those_points(store, chunks):
    filled(store, chunks)

    store.delete([point_id(chunks[0].id), point_id(chunks[1].id)])
    store.delete([])

    assert store.count() == len(chunks) - 2
    assert point_id(chunks[0].id) not in store.existing()


# --- search ----------------------------------------------------------------------------------


def test_search_returns_the_nearest_chunk_first_with_its_place(store, chunks):
    embedder = filled(store, chunks)
    target = next(c for c in chunks if c.qualname == "read_items")

    hits = store.search(embedder.embed_query("list the items read_items limit"), limit=3)

    assert hits[0].chunk_id == target.id
    assert (hits[0].path, hits[0].qualified_name, hits[0].kind) == (
        "app/main.py",
        "read_items",
        "function",
    )
    assert (hits[0].start_line, hits[0].end_line) == (target.start_line, target.end_line)
    assert hits[0].text == target.text and hits[0].is_test is False
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    assert len(hits) == 3


def test_search_filters_by_kind_and_accepts_several_kinds(store, chunks):
    embedder = filled(store, chunks)
    query = embedder.embed_query("include mount prefix path router items")

    methods = store.search(query, limit=10, kinds=["method"])
    both = store.search(query, limit=10, kinds=["method", "function"])

    assert methods and {h.kind for h in methods} == {"method"}
    assert {h.kind for h in both} == {"method", "function"}


def test_search_can_leave_the_tests_out(store, chunks):
    embedder = filled(store, chunks)
    query = embedder.embed_query("test read items assert")

    assert any(h.is_test for h in store.search(query, limit=10))
    assert not any(h.is_test for h in store.search(query, limit=10, include_tests=False))


def test_search_filters_combine(store, chunks):
    embedder = filled(store, chunks)

    hits = store.search(
        embedder.embed_query("read items"), limit=10, kinds=["function"], include_tests=False
    )

    assert hits and all(h.kind == "function" and not h.is_test for h in hits)


def test_search_in_an_empty_collection_finds_nothing(store):
    assert store.search([0.1] * DIM, limit=5) == []


# --- the connection --------------------------------------------------------------------------


def test_the_default_connection_is_a_folder_under_data_index(monkeypatch):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_PATH", raising=False)
    monkeypatch.delenv("INDEX_DIR", raising=False)

    settings = Settings(_env_file=None)

    assert client_options(settings) == {"path": str(settings.qdrant_path)}
    assert settings.qdrant_path.as_posix() == "data/index/qdrant"
    assert settings.qdrant_collection == "chunks_hybrid"


def test_one_setting_switches_to_server_mode(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")

    assert client_options(Settings(_env_file=None)) == {"url": "http://localhost:6333"}


def test_connect_creates_the_folder_and_opens_it(monkeypatch, tmp_path):
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "deep" / "qdrant"))
    monkeypatch.delenv("QDRANT_URL", raising=False)

    client = connect(Settings(_env_file=None))
    try:
        assert (tmp_path / "deep" / "qdrant").is_dir()
        assert client.get_collections().collections == []
    finally:
        client.close()


def test_the_index_folder_is_ignored_by_git():
    from pathlib import Path

    ignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8")

    assert "data/index/" in ignore.splitlines()


# --- chunks by id ----------------------------------------------------------------------------


def test_chunks_come_back_by_id_in_the_order_asked_and_missing_ids_are_left_out(store, chunks):
    filled(store, chunks)
    wanted = [chunks[2].id, "no-such-chunk", chunks[0].id]

    got = store.get_chunks(wanted)

    assert [hit.chunk_id for hit in got] == [chunks[2].id, chunks[0].id]
    assert got[0].text == chunks[2].text and got[0].path == chunks[2].path
    assert (got[0].start_line, got[0].end_line) == (chunks[2].start_line, chunks[2].end_line)
    assert got[0].score == 0.0


def test_no_ids_ask_the_index_nothing(store):
    assert store.get_chunks([]) == []
