from collections.abc import Iterator

import pytest
from index_helpers import chunks_of, source_files, texts_of
from qdrant_client import QdrantClient, models

from coderag.embed.fake import FakeEmbedder
from coderag.index.sparse import SparseEncoder, average_length, document_text
from coderag.index.store import (
    AVERAGE_LENGTH_KEY,
    SPARSE_NAME,
    ChunkStore,
    IndexMismatchError,
    point_id,
)

DIM = 8
MODEL = "fake-embedder"


@pytest.fixture
def client(tmp_path) -> Iterator[QdrantClient]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


@pytest.fixture
def chunks():
    return chunks_of(source_files())


@pytest.fixture
def store(client, chunks) -> ChunkStore:
    store = ChunkStore(client, "chunks", DIM, MODEL)
    store.ensure(average_length=average_length(texts_of(chunks)))
    texts = texts_of(chunks)
    store.upsert(chunks, texts, FakeEmbedder(dim=DIM, model=MODEL).embed_documents(texts))
    return store


def test_the_collection_has_a_sparse_vector_with_the_idf_modifier(client, store):
    params = client.get_collection("chunks").config.params

    assert set(params.sparse_vectors) == {SPARSE_NAME}
    assert params.sparse_vectors[SPARSE_NAME].modifier == models.Modifier.IDF


def test_the_average_length_is_kept_in_the_collection(client, chunks, store):
    length = average_length(texts_of(chunks))

    assert client.get_collection("chunks").config.metadata[AVERAGE_LENGTH_KEY] == length
    # A store opened later reads it from the collection, it is not given again.
    assert ChunkStore(client, "chunks", DIM, MODEL).encoder.average_length == length


def test_recreate_keeps_the_new_average_length(client, store):
    ChunkStore(client, "chunks", DIM, MODEL).ensure(recreate=True, average_length=42.0)

    assert ChunkStore(client, "chunks", DIM, MODEL).encoder.average_length == 42.0


def test_every_point_has_the_sparse_vector_of_its_text(store, chunks):
    encoder = SparseEncoder(store.encoder.average_length)
    chunk = next(c for c in chunks if c.qualname == "Router.include")
    text = texts_of([chunk])[0]

    record = store.retrieve([point_id(chunk.id)])[0]
    expected = encoder.document(document_text(text))

    assert tuple(record.vector[SPARSE_NAME].indices) == expected.indices
    assert tuple(record.vector[SPARSE_NAME].values) == pytest.approx(expected.values)


def test_a_collection_without_the_sparse_vector_is_an_error(client):
    client.create_collection(
        "old",
        vectors_config={"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
    )

    with pytest.raises(IndexMismatchError, match="no sparse vector.*migrate-sparse"):
        ChunkStore(client, "old", DIM, MODEL).ensure()


def test_a_collection_without_the_average_length_is_an_error(client):
    client.create_collection(
        "odd",
        vectors_config={"dense": models.VectorParams(size=DIM, distance=models.Distance.COSINE)},
        sparse_vectors_config={
            SPARSE_NAME: models.SparseVectorParams(modifier=models.Modifier.IDF)
        },
    )

    with pytest.raises(IndexMismatchError, match="average length"):
        ChunkStore(client, "odd", DIM, MODEL).ensure()


def test_sparse_search_finds_the_chunk_that_has_the_identifier(store, chunks):
    hits = store.search_sparse("shout", limit=3)

    assert hits[0].qualified_name == "shout"
    assert hits[0].path == "app/helpers.py"
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_sparse_search_matches_the_pieces_of_an_identifier(store):
    # "read items" are the pieces of read_items; no chunk has the two words apart.
    hits = store.search_sparse("read items", limit=5, include_tests=False)

    assert hits[0].qualified_name == "read_items"


def test_a_rare_word_counts_for_more_than_a_common_one(store):
    # "return" is in several chunks, "shout" in one: the one with "shout" comes first.
    assert store.search_sparse("return shout", limit=5)[0].qualified_name == "shout"


def test_sparse_search_does_not_need_an_embedder(store):
    assert store.search_sparse("include", limit=1)[0].qualified_name == "Router.include"


def test_sparse_search_filters_by_kind_and_leaves_the_tests_out(store):
    assert {h.kind for h in store.search_sparse("read items", limit=10, kinds=["function"])} == {
        "function"
    }
    assert any(h.is_test for h in store.search_sparse("test read items", limit=10))
    assert not any(
        h.is_test for h in store.search_sparse("test read items", limit=10, include_tests=False)
    )


def test_sparse_search_finds_nothing_for_words_that_are_nowhere(store):
    assert store.search_sparse("zzyzx", limit=5) == []


def test_sparse_search_finds_nothing_for_a_query_without_words(store):
    assert store.search_sparse("?! a", limit=5) == []


def test_sparse_search_in_an_empty_collection_finds_nothing(client):
    empty = ChunkStore(client, "empty", DIM, MODEL)
    empty.ensure()

    assert empty.search_sparse("anything", limit=5) == []


def test_a_changed_chunk_replaces_its_sparse_vector(store, chunks):
    chunk = next(c for c in chunks if c.qualname == "shout")
    other = next(c for c in chunks if c.qualname == "Router.mount")
    # The same point, now with the text of another chunk.
    store.put(
        [point_id(chunk.id)],
        [store.retrieve([point_id(chunk.id)])[0].payload],
        [[0.1] * DIM],
        texts_of([other]),
    )

    assert store.count() == len(chunks)
    assert store.search_sparse("shout", limit=3) == []  # the word is in no sparse vector now
    found = {h.chunk_id for h in store.search_sparse("mount", limit=5)}
    assert {chunk.id, other.id} <= found


def test_put_needs_as_many_parts_as_points(store):
    with pytest.raises(ValueError):
        store.put(["a"], [{}, {}], [[0.0] * DIM], ["text"])
