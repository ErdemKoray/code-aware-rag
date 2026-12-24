from collections.abc import Iterator

import pytest
from index_helpers import APP, chunks_of, source_files, texts_of
from qdrant_client import QdrantClient, models

from coderag.chunking.chunker import chunk_source
from coderag.embed.fake import FakeEmbedder
from coderag.index import migrate as migrate_module
from coderag.index.migrate import (
    DENSE_TOLERANCE,
    MigrationError,
    check_source,
    migrate,
    verify_copy,
)
from coderag.index.sparse import SparseEncoder, average_length, document_text
from coderag.index.store import (
    SPARSE_NAME,
    VECTOR_NAME,
    ChunkStore,
    payload_of,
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
def chunks():
    return chunks_of(source_files())


@pytest.fixture
def source(client, chunks) -> ChunkStore:
    """A collection as sprint 08 made it: a dense vector per chunk and nothing else."""
    client.create_collection(
        "old",
        vectors_config={
            VECTOR_NAME: models.VectorParams(size=DIM, distance=models.Distance.COSINE)
        },
    )
    texts = texts_of(chunks)
    vectors = FakeEmbedder(dim=DIM, model=MODEL).embed_documents(texts)
    client.upsert(
        "old",
        points=[
            models.PointStruct(
                id=point_id(chunk.id),
                vector={VECTOR_NAME: vector},
                payload=payload_of(chunk, text_hash(text), MODEL),
            )
            for chunk, text, vector in zip(chunks, texts, vectors, strict=True)
        ],
    )
    return ChunkStore(client, "old", DIM, MODEL)


@pytest.fixture
def target(client) -> ChunkStore:
    return ChunkStore(client, "new", DIM, MODEL)


@pytest.fixture
def copied(source, target, chunks) -> ChunkStore:
    migrate(source, target, chunks)
    return target


# --- the copy ----------------------------------------------------------------------------------


def test_every_point_is_copied_with_its_payload_and_dense_vector(source, target, chunks):
    assert migrate(source, target, chunks) == len(chunks)

    assert target.count() == source.count() == len(chunks)
    old = {str(r.id): r for r in source.records(with_vectors=True)}
    for record in target.records(with_vectors=True):
        before = old[str(record.id)]
        assert record.payload == before.payload
        assert record.vector[VECTOR_NAME] == pytest.approx(
            before.vector[VECTOR_NAME], abs=DENSE_TOLERANCE
        )


def test_the_sparse_vector_is_made_from_the_text_of_the_chunk(copied, chunks):
    encoder = SparseEncoder(average_length(texts_of(chunks)))
    chunk = next(c for c in chunks if c.qualname == "Router.mount")
    expected = encoder.document(document_text(texts_of([chunk])[0]))

    record = copied.retrieve([point_id(chunk.id)])[0]

    assert tuple(record.vector[SPARSE_NAME].indices) == expected.indices
    assert tuple(record.vector[SPARSE_NAME].values) == pytest.approx(expected.values)


def test_the_target_keeps_the_average_length_of_the_chunks(copied, chunks):
    assert copied.encoder.average_length == average_length(texts_of(chunks))


def test_the_copy_can_be_searched_by_words_at_once(copied):
    assert copied.search_sparse("shout", limit=1)[0].qualified_name == "shout"


def test_copying_again_changes_nothing(source, target, chunks):
    migrate(source, target, chunks)
    migrate(source, target, chunks)

    assert target.count() == len(chunks)
    assert verify_copy(source, target, chunks).ok


def test_recreate_starts_the_target_over(source, target, chunks):
    migrate(source, target, chunks)
    target.delete([point_id(chunks[0].id)])

    migrate(source, target, chunks, recreate=True)

    assert target.count() == len(chunks)


def test_progress_is_reported_after_each_batch(source, target, chunks, monkeypatch):
    monkeypatch.setattr(migrate_module, "BATCH", 2)
    seen: list[tuple[int, int]] = []

    migrate(source, target, chunks, on_progress=lambda done, total: seen.append((done, total)))

    assert seen[0] == (2, len(chunks))
    assert seen[-1] == (len(chunks), len(chunks))


def test_the_source_is_left_as_it_was(source, target, chunks):
    before = {str(r.id): (r.payload, r.vector) for r in source.records(with_vectors=True)}

    migrate(source, target, chunks)

    after = {str(r.id): (r.payload, r.vector) for r in source.records(with_vectors=True)}
    assert after == before
    assert SPARSE_NAME not in next(iter(source.records(with_vectors=True))).vector


# --- the source must be the chunks ---------------------------------------------------------------


def test_a_source_that_lacks_a_chunk_is_refused_and_nothing_is_copied(
    client, source, target, chunks
):
    source.delete([point_id(chunks[0].id)])

    with pytest.raises(MigrationError, match="1 missing"):
        migrate(source, target, chunks)

    assert not client.collection_exists("new")


def test_a_source_with_a_point_no_chunk_wants_is_refused(source, target, chunks):
    with pytest.raises(MigrationError, match="1 not wanted"):
        check_source(source, chunks[1:])


def test_a_source_made_from_another_text_is_refused(source, target):
    other = chunks_of(
        [
            type(f)(f.path, f.source, f.is_test, chunk_source(APP + b"\nX = 1\n", f.path, 4_000))
            for f in source_files()
        ]
    )

    with pytest.raises(MigrationError, match="made from another text"):
        check_source(source, other)


# --- the check -----------------------------------------------------------------------------------


def test_a_faithful_copy_passes_every_check(source, copied, chunks):
    result = verify_copy(source, copied, chunks, samples=100, searches=5)

    assert result.ok, result.problems
    assert result.source_points == result.target_points == len(chunks)
    assert result.sampled == len(chunks)  # fewer chunks than samples: all of them
    assert result.searches == 5
    assert result.max_dense_difference <= DENSE_TOLERANCE


def test_the_sample_is_a_part_of_the_points_when_there_are_many(source, copied, chunks):
    assert verify_copy(source, copied, chunks, samples=3, searches=2).sampled == 3


def test_the_sample_is_the_same_for_the_same_seed(source, copied, chunks, monkeypatch):
    seen: list[list[str]] = []
    original = copied.retrieve
    monkeypatch.setattr(copied, "retrieve", lambda ids: seen.append(list(ids)) or original(ids))

    verify_copy(source, copied, chunks, samples=3, searches=0, seed=7)
    verify_copy(source, copied, chunks, samples=3, searches=0, seed=7)

    assert seen[0] == seen[1]


def test_a_missing_point_is_found(source, copied, chunks):
    copied.delete([point_id(chunks[0].id)])

    result = verify_copy(source, copied, chunks)

    assert not result.ok
    assert any("counts differ" in p for p in result.problems)
    assert any("ids differ" in p for p in result.problems)


def test_a_changed_dense_vector_is_found(source, copied, chunks, client):
    target = point_id(chunks[1].id)
    client.update_vectors(
        "new",
        points=[models.PointVectors(id=target, vector={VECTOR_NAME: [1.0] + [0.0] * (DIM - 1)})],
    )

    result = verify_copy(source, copied, chunks)

    assert any(target in p and "dense vector differs" in p for p in result.problems)


def test_a_changed_payload_is_found(source, copied, chunks, client):
    target = point_id(chunks[2].id)
    client.set_payload("new", payload={"start_line": 9999}, points=[target])

    result = verify_copy(source, copied, chunks)

    assert any(target in p and "payload differs" in p for p in result.problems)


def test_a_wrong_sparse_vector_is_found(source, copied, chunks, client):
    chunk = chunks[0]
    record = copied.retrieve([point_id(chunk.id)])[0]
    copied.put(
        [point_id(chunk.id)],
        [record.payload],
        [record.vector[VECTOR_NAME]],
        ["something else entirely"],
    )

    result = verify_copy(source, copied, chunks)

    assert any(point_id(chunk.id) in p and "sparse vector" in p for p in result.problems)


def test_a_dense_index_that_does_not_search_alike_is_found(source, copied, chunks, client):
    # Two points swap their dense vectors in the copy: every payload and sparse vector is right,
    # but the nearest chunks are not.
    first, second = point_id(chunks[0].id), point_id(chunks[1].id)
    one = copied.retrieve([first])[0].vector[VECTOR_NAME]
    two = copied.retrieve([second])[0].vector[VECTOR_NAME]
    client.update_vectors(
        "new",
        points=[
            models.PointVectors(id=first, vector={VECTOR_NAME: two}),
            models.PointVectors(id=second, vector={VECTOR_NAME: one}),
        ],
    )

    result = verify_copy(source, copied, chunks)

    assert any("own nearest chunk" in p for p in result.problems)
