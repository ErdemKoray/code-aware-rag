from collections.abc import Iterator

import pytest
from index_helpers import APP, HELPERS, TESTS, build_dense_only, chunks_of, source_files
from qdrant_client import QdrantClient, models
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.index import sparse
from coderag.index.migrate import MigrationError, migrate, open_source
from coderag.index.reencode import fingerprint, reencode_sparse
from coderag.index.store import VECTOR_NAME, ChunkStore, point_id

DIM = 8
MODEL = "fake-embedder"
runner = CliRunner()


@pytest.fixture
def client(tmp_path) -> Iterator[QdrantClient]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    yield client
    client.close()


@pytest.fixture
def chunks():
    return chunks_of(source_files())


@pytest.fixture
def old(client, chunks) -> ChunkStore:
    build_dense_only(client, "old", chunks, DIM, MODEL)
    return open_source(client, "old")


@pytest.fixture
def store(client, old, chunks) -> ChunkStore:
    target = ChunkStore(client, "hybrid", DIM, MODEL)
    migrate(old, target, chunks)
    return target


def with_marker(monkeypatch) -> None:
    """Another tokenizer: every text, and every query, also has the token `zzmarker`."""
    real = sparse.tokenize
    monkeypatch.setattr(sparse, "tokenize", lambda text: [*real(text), "zzmarker"])


def test_reencoding_with_nothing_changed_changes_nothing(store, chunks):
    result = reencode_sparse(store, chunks)

    assert result.ok, result.problems
    assert result.points == len(chunks)
    assert result.sparse_changed == 0
    assert result.dense_unchanged
    assert result.average_length_before == pytest.approx(result.average_length_after)


def test_a_new_tokenizer_changes_every_sparse_vector_and_nothing_else(store, chunks, monkeypatch):
    before = fingerprint(store)
    assert store.search_sparse("zzmarker") == []
    with_marker(monkeypatch)

    result = reencode_sparse(store, chunks)

    assert result.ok, result.problems
    assert result.sparse_changed == len(chunks)
    assert result.dense_unchanged and fingerprint(store) == before
    assert len(store.search_sparse("zzmarker", limit=100)) == len(chunks)


def test_the_new_average_length_is_kept_in_the_collection(client, store, chunks, monkeypatch):
    with_marker(monkeypatch)

    result = reencode_sparse(store, chunks)

    assert result.average_length_after == pytest.approx(result.average_length_before + 1)
    assert ChunkStore(client, "hybrid", DIM, MODEL).encoder.average_length == pytest.approx(
        result.average_length_after
    )


def test_a_reencoded_collection_searches_like_one_made_with_the_new_tokenizer(
    client, old, store, chunks, monkeypatch
):
    # The document frequencies behind the IDF must follow the replaced vectors.
    with_marker(monkeypatch)
    reencode_sparse(store, chunks)
    fresh = ChunkStore(client, "fresh", DIM, MODEL)
    migrate(old, fresh, chunks)

    for query in ("zzmarker read items", "shout", "include mount", "return"):
        again = [(h.chunk_id, h.score) for h in store.search_sparse(query, limit=20)]
        built = [(h.chunk_id, h.score) for h in fresh.search_sparse(query, limit=20)]
        assert [c for c, _ in again] == [c for c, _ in built]
        assert [s for _, s in again] == pytest.approx([s for _, s in built])


def test_a_collection_that_is_not_these_chunks_is_refused_and_left_alone(store, chunks):
    store.delete([point_id(chunks[0].id)])
    before = fingerprint(store)

    with pytest.raises(MigrationError, match="1 missing"):
        reencode_sparse(store, chunks)

    assert fingerprint(store) == before


def test_a_change_of_the_dense_vectors_is_reported(client, store, chunks, monkeypatch):
    original = store.replace_sparse

    def careless(ids, texts):
        original(ids, texts)
        client.update_vectors(
            "hybrid",
            points=[
                models.PointVectors(id=ids[0], vector={VECTOR_NAME: [1.0] + [0.0] * (DIM - 1)})
            ],
        )

    monkeypatch.setattr(store, "replace_sparse", careless)

    result = reencode_sparse(store, chunks)

    assert not result.ok and not result.dense_unchanged
    assert any("dense vectors or the payloads changed" in p for p in result.problems)


def test_progress_is_reported(store, chunks, monkeypatch):
    monkeypatch.setattr("coderag.index.reencode.BATCH", 2)
    seen = []

    reencode_sparse(store, chunks, on_progress=lambda done, total: seen.append((done, total)))

    assert seen[0] == (2, len(chunks)) and seen[-1] == (len(chunks), len(chunks))


# --- the command ---------------------------------------------------------------------------------


@pytest.fixture
def command(monkeypatch, tmp_path, client, store):
    client.close()
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "hybrid")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")

    def no_embedder(settings):
        raise AssertionError("the embedding service must not be touched")

    monkeypatch.setattr(cli, "make_embedder", no_embedder)
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    return repo


def test_the_command_reencodes_without_the_embedder(command):
    result = runner.invoke(app, ["reencode-sparse"], env={"REPO_PATH": str(command)})

    assert result.exit_code == 0, result.output
    assert "sparse vectors that changed: 0" in result.output
    assert "dense vectors and payloads unchanged" in result.output
    assert "Done; nothing was sent" in result.output


def test_the_command_refuses_a_repository_that_is_not_the_index(command):
    (command / "app" / "main.py").write_bytes(APP + b"\nEXTRA = 1\n")

    result = runner.invoke(app, ["reencode-sparse"], env={"REPO_PATH": str(command)})

    assert result.exit_code == 1 and "made from another text" in result.output


def test_the_command_says_when_there_is_no_collection(command):
    result = runner.invoke(
        app, ["reencode-sparse", "--collection", "nowhere"], env={"REPO_PATH": str(command)}
    )

    assert result.exit_code == 1 and "no collection 'nowhere'" in result.output


def test_the_command_needs_a_repository(command, tmp_path):
    result = runner.invoke(app, ["reencode-sparse"], env={"REPO_PATH": str(tmp_path / "none")})

    assert result.exit_code == 2 and "not a directory" in result.output
