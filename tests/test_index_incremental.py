from collections.abc import Iterator, Sequence

import pytest
from index_helpers import APP, FILES, HELPERS, chunks_for_files, source_files
from qdrant_client import QdrantClient

from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.index.manifest import Manifest
from coderag.index.pipeline import index_chunks, plan_index, select_chunks
from coderag.index.sparse import average_length
from coderag.index.store import ChunkStore, IndexMismatchError, point_id, text_hash

DIM = 8
MODEL = "fake-embedder"


class Recorder(FakeEmbedder):
    """A fake that remembers every text it was asked to embed."""

    def __init__(self) -> None:
        super().__init__(dim=DIM, model=MODEL)
        self.sent: list[str] = []

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.sent.extend(texts)
        return super().embed_documents(texts)


@pytest.fixture
def client(tmp_path) -> Iterator[QdrantClient]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


@pytest.fixture
def store(client) -> ChunkStore:
    store = ChunkStore(client, "hybrid", DIM, MODEL)
    store.ensure()
    return store


@pytest.fixture
def manifest(tmp_path) -> Iterator[Manifest]:
    manifest = Manifest.open(tmp_path / "manifest.sqlite", "hybrid", MODEL, DIM)
    yield manifest
    manifest.close()


def run(files, store, manifest, embedder=None, **options):
    embedder = embedder or Recorder()
    chunks = chunks_for_files(files)
    result = index_chunks(chunks, embedder, store, manifest, **options)
    return result, embedder, chunks


def points_of(store: ChunkStore) -> dict[str, dict]:
    return store.payloads()


def assert_consistent(store: ChunkStore, manifest: Manifest, chunks) -> None:
    """The index, the manifest and the repository say the same."""
    wanted = {chunk.id for chunk in chunks}
    assert {p["chunk_id"] for p in points_of(store).values()} == wanted
    assert set(manifest.entries()) == wanted
    assert {e.point_id for e in manifest.entries().values()} == set(points_of(store))


def test_the_first_run_embeds_everything_and_fills_the_manifest(store, manifest):
    result, embedder, chunks = run(FILES, store, manifest)

    assert result.embedded == result.added == len(chunks) and result.updated == 0
    assert len(embedder.sent) == len(chunks)
    assert_consistent(store, manifest, chunks)


def test_the_second_run_makes_no_embedding_call_at_all(store, manifest):
    run(FILES, store, manifest)

    result, embedder, chunks = run(FILES, store, manifest)

    assert embedder.stats.calls == 0 and embedder.sent == []
    assert (result.embedded, result.deleted, result.moved) == (0, 0, 0)
    assert result.unchanged == result.already_done == len(chunks)
    assert result.tokens == 0 and result.requests == 0
    assert_consistent(store, manifest, chunks)


def test_an_edited_function_is_the_only_thing_embedded(store, manifest):
    run(FILES, store, manifest)
    edited = APP.replace(b'return os.listdir(".")[:limit]', b"return sorted_listing(limit)")

    result, embedder, chunks = run({**FILES, "app/main.py": edited}, store, manifest)

    assert len(embedder.sent) == 1 and "sorted_listing" in embedder.sent[0]
    assert (result.added, result.updated, result.deleted) == (0, 1, 1)
    assert (result.files_changed, result.files_added, result.files_deleted) == (1, 0, 0)
    assert_consistent(store, manifest, chunks)
    assert [h.qualified_name for h in store.search_sparse("sorted_listing", limit=3)] == [
        "read_items"
    ]
    assert store.search_sparse("listdir", limit=3) == []  # the old text left the sparse index


def test_a_new_method_embeds_the_method_and_the_header_that_lists_it(store, manifest):
    run(FILES, store, manifest)
    edited = APP + b"\n    def remove(self, path: str):\n        return None\n"

    result, embedder, chunks = run({**FILES, "app/main.py": edited}, store, manifest)

    assert len(embedder.sent) == 2
    assert any("def remove" in text for text in embedder.sent)
    assert any("# methods:" in text and "def remove" in text for text in embedder.sent)
    assert (result.added, result.updated, result.deleted) == (1, 1, 0)
    assert_consistent(store, manifest, chunks)


def test_lines_shifting_costs_no_embedding_but_updates_the_payload(store, manifest):
    run(FILES, store, manifest)

    result, embedder, chunks = run({**FILES, "app/main.py": b"\n\n\n" + APP}, store, manifest)

    assert embedder.stats.calls == 0
    assert result.moved > 0 and result.embedded == 0 and result.deleted == 0
    assert_consistent(store, manifest, chunks)
    payloads = points_of(store)
    for chunk in chunks:
        payload = payloads[point_id(chunk.id)]
        assert (payload["start_line"], payload["end_line"]) == (chunk.start_line, chunk.end_line)
        assert payload["text_hash"] == text_hash(embedding_text(chunk))
    # and the next run finds nothing to do
    again, embedder2, _ = run({**FILES, "app/main.py": b"\n\n\n" + APP}, store, manifest)
    assert again.moved == 0 and again.unchanged == len(chunks) and embedder2.stats.calls == 0


def test_a_deleted_file_leaves_no_trace(store, manifest):
    run(FILES, store, manifest)
    files = {k: v for k, v in FILES.items() if k != "tests/test_main.py"}

    result, embedder, chunks = run(files, store, manifest)

    assert embedder.stats.calls == 0 and result.files_deleted == 1 and result.deleted >= 1
    assert_consistent(store, manifest, chunks)
    assert all(p["file_path"] != "tests/test_main.py" for p in points_of(store).values())
    assert "tests/test_main.py" not in manifest.paths()
    assert store.search_sparse("assert", limit=5) == []  # a word only the tests have


def test_a_deleted_function_loses_its_point(store, manifest):
    run(FILES, store, manifest)
    helpers = HELPERS.replace(b"def shout(text: str) -> str:\n    return text.upper()\n", b"")

    result, embedder, chunks = run({**FILES, "app/helpers.py": helpers}, store, manifest)

    assert result.deleted == 1 and embedder.stats.calls == 0
    assert_consistent(store, manifest, chunks)
    assert store.search_sparse("shout", limit=3) == []


def test_a_new_file_is_embedded(store, manifest):
    run(FILES, store, manifest)

    result, embedder, chunks = run(
        {**FILES, "app/new.py": b"def fresh_name():\n    return 1\n"}, store, manifest
    )

    assert result.files_added == 1 and len(embedder.sent) == result.embedded >= 1
    assert_consistent(store, manifest, chunks)


def test_leaving_the_tests_out_removes_their_points(store, manifest):
    run(FILES, store, manifest)
    chunks = select_chunks([f for f in source_files() if not f.is_test])

    result = index_chunks(chunks, Recorder(), store, manifest)

    assert result.embedded == 0 and result.deleted > 0
    assert_consistent(store, manifest, chunks)
    assert all(not p["is_test"] for p in points_of(store).values())


# --- interruptions -----------------------------------------------------------------------------


class FailsOnSecondGroup(Recorder):
    def embed_documents(self, texts):
        if self.stats.calls >= 1:
            raise EmbeddingError("rate limit")
        return super().embed_documents(texts)


def test_a_failed_run_keeps_what_was_stored_and_the_next_run_does_only_the_rest(store, manifest):
    chunks = chunks_for_files(FILES)
    first = FailsOnSecondGroup()
    with pytest.raises(EmbeddingError):
        index_chunks(chunks, first, store, manifest, group_size=3)
    assert 0 < manifest.count() < len(chunks)
    assert manifest.count() == store.count() == 3

    second = Recorder()
    result = index_chunks(chunks, second, store, manifest, group_size=3)

    assert result.already_done == 3 and result.embedded == len(chunks) - 3
    assert set(second.sent).isdisjoint(first.sent)
    assert_consistent(store, manifest, chunks)


def test_a_crash_between_the_points_and_their_rows_loses_nothing(store, manifest, monkeypatch):
    chunks = chunks_for_files(FILES)
    original = manifest.put
    calls = []

    def put(entries):
        entries = list(entries)
        if entries:
            calls.append(1)
            if len(calls) == 2:  # the rows of the second group are not written
                raise RuntimeError("crash")
        original(entries)

    monkeypatch.setattr(manifest, "put", put)
    with pytest.raises(RuntimeError):
        index_chunks(chunks, Recorder(), store, manifest, group_size=3)
    monkeypatch.undo()
    assert store.count() == 6 and manifest.count() == 3  # the points are ahead of the rows

    second = Recorder()
    result = index_chunks(chunks, second, store, manifest, group_size=3)

    assert result.embedded == len(chunks) - 6  # the six stored points were taken in, not redone
    assert_consistent(store, manifest, chunks)


def test_a_lost_manifest_is_rebuilt_from_the_points_without_embedding(tmp_path, store, manifest):
    run(FILES, store, manifest)
    manifest.clear()

    result, embedder, chunks = run(FILES, store, manifest)

    assert embedder.stats.calls == 0 and result.embedded == 0
    assert_consistent(store, manifest, chunks)


def test_a_row_whose_point_is_gone_is_embedded_again(store, manifest):
    _, _, chunks = run(FILES, store, manifest)
    store.delete([point_id(chunks[2].id)])

    result, embedder, _ = run(FILES, store, manifest)

    assert result.embedded == 1 and len(embedder.sent) == 1
    assert_consistent(store, manifest, chunks)


def test_a_point_no_chunk_wants_and_no_row_knows_is_removed(store, manifest):
    _, _, chunks = run(FILES, store, manifest)
    manifest.clear()
    extra = chunks_for_files({"gone/old.py": b"def old():\n    return 1\n"})
    store.upsert(extra, [embedding_text(c) for c in extra], [[0.1] * DIM for _ in extra])

    result, embedder, _ = run(FILES, store, manifest)

    assert result.deleted == len(extra) and embedder.stats.calls == 0
    assert_consistent(store, manifest, chunks)


# --- an index made before the manifest ---------------------------------------------------------


def legacy(client, chunks) -> ChunkStore:
    """A collection as sprint 08 and 09 left it: payloads without `embed_hash`."""
    store = ChunkStore(client, "legacy", DIM, MODEL)
    store.ensure()
    build_points = [embedding_text(c) for c in chunks]
    store.upsert(
        chunks, build_points, FakeEmbedder(dim=DIM, model=MODEL).embed_documents(build_points)
    )
    for point in store.payloads():
        client.delete_payload("legacy", keys=["embed_hash"], points=[point])
    return store


def test_an_index_from_before_the_manifest_is_taken_in_without_embedding(client, tmp_path):
    chunks = chunks_for_files(FILES)
    store = legacy(client, chunks)
    assert all("embed_hash" not in p for p in points_of(store).values())
    manifest = Manifest.open(tmp_path / "legacy.sqlite", "legacy", MODEL, DIM)

    embedder = Recorder()
    result = index_chunks(chunks, embedder, store, manifest)

    assert embedder.stats.calls == 0 and result.embedded == 0 and result.unchanged == len(chunks)
    assert_consistent(store, manifest, chunks)
    assert all("embed_hash" in p for p in points_of(store).values())  # for a later crash
    manifest.close()


def test_a_legacy_point_made_from_another_text_is_embedded_again(client, tmp_path):
    chunks = chunks_for_files(FILES)
    store = legacy(client, chunks)
    edited = chunks_for_files(
        {**FILES, "app/main.py": b"\n" + APP}
    )  # lines move, text_hash differs
    manifest = Manifest.open(tmp_path / "legacy.sqlite", "legacy", MODEL, DIM)

    embedder = Recorder()
    result = index_chunks(edited, embedder, store, manifest)

    # The old points were made from texts with other lines: not known to be current, so they are
    # made again once (after this the manifest knows what the vectors were made from).
    assert result.embedded == len([c for c in edited if c.path == "app/main.py"])
    assert_consistent(store, manifest, edited)
    manifest.close()


# --- looking before doing ----------------------------------------------------------------------


def test_the_plan_of_a_run_changes_nothing(store, manifest):
    _, _, chunks = run(FILES, store, manifest)
    edited = chunks_for_files({**FILES, "app/main.py": b"\n\n" + APP + b"\nX = 1\n"})
    before = (store.count(), manifest.entries(), points_of(store))

    plan, reconciled = plan_index(edited, store, manifest)

    assert plan.embed and not plan.nothing_to_do
    assert (store.count(), manifest.entries(), points_of(store)) == before
    assert reconciled.drop == () and reconciled.adopt == ()


def test_the_plan_without_a_collection_or_a_manifest_adds_everything(tmp_path):
    chunks = chunks_for_files(FILES)
    empty = Manifest.open(":memory:", "hybrid")

    plan, _ = plan_index(chunks, None, empty)

    assert plan.added == len(chunks) and plan.estimated_tokens > 0


def test_the_plan_sees_what_a_crash_left(store, manifest):
    _, _, chunks = run(FILES, store, manifest)
    manifest.clear()

    plan, reconciled = plan_index(chunks, store, manifest)

    assert plan.nothing_to_do and len(reconciled.adopt) == len(chunks)
    assert manifest.count() == 0  # looking changed nothing


def test_points_of_another_model_are_refused(client, store, manifest):
    run(FILES, store, manifest)

    with pytest.raises(IndexMismatchError):
        ChunkStore(client, "hybrid", DIM, "other-model").payloads()


def test_the_result_tells_whether_the_sparse_weights_have_drifted(store, manifest):
    store.ensure(
        recreate=True,
        average_length=average_length(embedding_text(c) for c in chunks_for_files(FILES)),
    )
    result, _, _ = run(FILES, store, manifest)
    assert result.average_length_stored == pytest.approx(result.average_length_now)

    longer = APP + b"\n\ndef big():\n" + b"    value = compute(alpha, beta, gamma, delta)\n" * 400
    again, _, _ = run({**FILES, "app/main.py": longer}, store, manifest)

    assert again.average_length_now > again.average_length_stored * 1.5
