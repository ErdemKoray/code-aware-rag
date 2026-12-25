from collections.abc import Iterator, Sequence
from dataclasses import replace

import pytest
from index_helpers import chunks_of, source_files
from qdrant_client import QdrantClient

from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.index.pipeline import index_chunks, select_chunks
from coderag.index.store import ChunkStore, IndexMismatchError, point_id, text_hash

DIM = 8
MODEL = "fake-embedder"


class FlakyEmbedder(FakeEmbedder):
    """A fake that fails for good on the call after `ok_calls` calls (a rate limit, say)."""

    def __init__(self, ok_calls: int) -> None:
        super().__init__(dim=DIM, model=MODEL)
        self.ok_calls = ok_calls
        self.sent: list[str] = []

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if self.stats.calls >= self.ok_calls:
            raise EmbeddingError("rate limit")
        self.sent.extend(texts)
        return super().embed_documents(texts)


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
def files():
    return source_files()


def test_select_chunks_keeps_every_chunk_or_leaves_the_tests_out(files):
    every = select_chunks(files)
    without = select_chunks(files, include_tests=False)

    assert every == chunks_of(files)
    assert any(c.is_test for c in every)
    assert without and not any(c.is_test for c in without)
    assert len(without) < len(every)


def test_a_first_run_embeds_and_stores_every_chunk(store, files):
    chunks = select_chunks(files)
    embedder = FakeEmbedder(dim=DIM, model=MODEL)

    result = index_chunks(chunks, embedder, store)

    assert (result.chunks, result.embedded, result.already_done, result.deleted) == (
        len(chunks),
        len(chunks),
        0,
        0,
    )
    assert result.stored == store.count() == len(chunks)
    assert result.tokens == embedder.stats.tokens > 0
    assert result.requests == embedder.stats.requests > 0
    assert result.elapsed_seconds >= 0


def test_running_again_sends_nothing_to_the_embedder(store, files):
    chunks = select_chunks(files)
    index_chunks(chunks, FakeEmbedder(dim=DIM, model=MODEL), store)
    second = FakeEmbedder(dim=DIM, model=MODEL)

    result = index_chunks(chunks, second, store)

    assert (result.embedded, result.already_done, result.stored) == (0, len(chunks), len(chunks))
    assert second.stats.calls == 0 and result.tokens == 0


def test_an_interrupted_run_is_continued_without_sending_what_is_stored(store, files):
    chunks = select_chunks(files)
    assert len(chunks) > 3
    flaky = FlakyEmbedder(ok_calls=2)

    with pytest.raises(EmbeddingError):
        index_chunks(chunks, flaky, store, group_size=2)

    assert store.count() == 4  # two groups of two were stored before the failure
    resumed = FlakyEmbedder(ok_calls=100)

    result = index_chunks(chunks, resumed, store, group_size=2)

    assert (result.already_done, result.embedded) == (4, len(chunks) - 4)
    assert not set(resumed.sent) & set(flaky.sent)  # nothing sent twice
    assert sorted(resumed.sent + flaky.sent) == sorted(embedding_text(c) for c in chunks)
    assert store.count() == len(chunks)


def test_progress_is_reported_after_each_group(store, files):
    chunks = select_chunks(files)
    seen: list[tuple[int, int]] = []

    index_chunks(
        chunks,
        FakeEmbedder(dim=DIM, model=MODEL),
        store,
        group_size=3,
        on_progress=lambda done, total: seen.append((done, total)),
    )

    total = len(chunks)
    assert seen[0] == (0, total) and seen[-1] == (total, total)
    assert [done for done, _ in seen] == sorted(done for done, _ in seen)
    assert len(seen) == 1 + -(-total // 3)


def test_a_chunk_that_only_moved_keeps_its_vector_and_gets_a_new_payload(store, client, files):
    chunks = select_chunks(files)
    index_chunks(chunks, FakeEmbedder(dim=DIM, model=MODEL), store)
    before = client.retrieve("chunks", [point_id(chunks[1].id)], with_vectors=True)[0]
    moved = replace(
        chunks[1], start_line=chunks[1].start_line + 10, end_line=chunks[1].end_line + 10
    )
    assert embedding_text(moved) != embedding_text(chunks[1])
    again = FakeEmbedder(dim=DIM, model=MODEL)

    result = index_chunks([chunks[0], moved, *chunks[2:]], again, store)

    assert (result.embedded, result.moved, result.already_done) == (0, 1, len(chunks))
    assert again.stats.calls == 0
    after = client.retrieve("chunks", [point_id(moved.id)], with_vectors=True, with_payload=True)[0]
    assert after.vector == before.vector  # the dense vector was not made again
    assert after.payload["start_line"] == moved.start_line
    assert store.existing()[point_id(moved.id)] == text_hash(embedding_text(moved))
    assert store.count() == len(chunks)


def test_a_chunk_whose_context_changed_is_embedded_again(store, files):
    chunks = select_chunks(files)
    index_chunks(chunks, FakeEmbedder(dim=DIM, model=MODEL), store)
    position = next(i for i, c in enumerate(chunks) if c.kind.value == "method")
    changed = replace(chunks[position], context=chunks[position].context + "(Base)")
    assert embedding_text(changed) != embedding_text(chunks[position])
    again = FakeEmbedder(dim=DIM, model=MODEL)

    result = index_chunks([*chunks[:position], changed, *chunks[position + 1 :]], again, store)

    assert (result.embedded, result.updated, result.already_done) == (1, 1, len(chunks) - 1)
    assert again.stats.calls == 1
    assert store.count() == len(chunks)


def test_points_of_chunks_that_are_gone_are_removed(store, files):
    chunks = select_chunks(files)
    index_chunks(chunks, FakeEmbedder(dim=DIM, model=MODEL), store)

    result = index_chunks(chunks[:-2], FakeEmbedder(dim=DIM, model=MODEL), store)

    assert (result.deleted, result.embedded) == (2, 0)
    assert store.count() == len(chunks) - 2 == result.stored
    assert point_id(chunks[-1].id) not in store.existing()


def test_leaving_the_tests_out_removes_the_tests_of_an_earlier_run(store, files):
    index_chunks(select_chunks(files), FakeEmbedder(dim=DIM, model=MODEL), store)
    tests = [c for c in select_chunks(files) if c.is_test]

    result = index_chunks(
        select_chunks(files, include_tests=False), FakeEmbedder(dim=DIM, model=MODEL), store
    )

    assert result.deleted == len(tests) > 0
    assert result.stored == len(select_chunks(files, include_tests=False))
    hits = store.search([0.1] * DIM, limit=50)
    assert hits and not any(h.is_test for h in hits)


def test_an_index_of_another_model_is_refused_before_anything_is_sent(client, store, files):
    chunks = select_chunks(files)
    index_chunks(chunks, FakeEmbedder(dim=DIM, model=MODEL), store)
    other = FakeEmbedder(dim=DIM, model="another-model")
    other_store = ChunkStore(client, "chunks", DIM, "another-model")

    with pytest.raises(IndexMismatchError):
        index_chunks(chunks, other, other_store)

    assert other.stats.calls == 0


def test_no_chunks_leave_an_empty_collection(store):
    result = index_chunks([], FakeEmbedder(dim=DIM, model=MODEL), store)

    assert (result.chunks, result.embedded, result.stored) == (0, 0, 0)
