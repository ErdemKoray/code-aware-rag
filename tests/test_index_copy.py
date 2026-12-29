"""An index copied as it is to another Qdrant, and checked (S22). No server is needed: the copy
goes from one local folder to another, through the same code."""

import pytest
from index_helpers import APP, HELPERS, TESTS
from qdrant_client import QdrantClient, models
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.index.copy import CopyError, copy_index, open_collection, verify_index
from coderag.index.store import SPARSE_NAME, VECTOR_NAME, ChunkStore

runner = CliRunner()


@pytest.fixture
def indexed(monkeypatch, tmp_path):
    """A local index of three small files, made by `rag index`."""
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("VOYAGE_MODEL", "fake-embedder")
    monkeypatch.setenv("EMBEDDING_DIM", "8")
    fake = FakeEmbedder(dim=8, model="fake-embedder")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    assert runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)}).exit_code == 0
    return tmp_path


def stores(folder):
    local = QdrantClient(path=str(folder / "qdrant"))
    other = QdrantClient(path=str(folder / "copy"))
    source = open_collection(local, "test_chunks")
    return source, ChunkStore(other, "copied", source.dim, source.model)


def test_the_copy_holds_the_same_points_vectors_and_searches(indexed):
    source, target = stores(indexed)
    seen: list[tuple[int, int]] = []

    copied = copy_index(source, target, on_progress=lambda done, total: seen.append((done, total)))
    result = verify_index(source, target)

    assert copied == source.count() == target.count() > 3
    assert seen[-1] == (copied, copied)
    assert result.ok, result.problems
    assert result.sampled == result.source_points and result.searches > 0
    assert target.encoder.average_length == source.encoder.average_length


def test_copying_again_writes_over_and_recreate_starts_afresh(indexed):
    source, target = stores(indexed)
    copy_index(source, target)

    copy_index(source, target)
    copy_index(source, target, recreate=True)

    assert verify_index(source, target).ok


@pytest.mark.parametrize("damage", ["payload", "dense", "sparse", "missing"])
def test_a_difference_in_the_copy_is_found(indexed, damage):
    source, target = stores(indexed)
    copy_index(source, target)
    point = next(iter(target.records())).id
    client = target._client
    if damage == "payload":
        client.set_payload("copied", payload={"start_line": 999}, points=[point])
    elif damage == "missing":
        target.delete([point])
    else:
        vector = (
            {VECTOR_NAME: [1.0] + [0.0] * 7}
            if damage == "dense"
            else {SPARSE_NAME: models.SparseVector(indices=[1], values=[1.0])}
        )
        client.update_vectors("copied", points=[models.PointVectors(id=point, vector=vector)])

    result = verify_index(source, target)

    assert not result.ok
    words = {"payload": "payload", "dense": "dense", "sparse": "sparse", "missing": "missing"}
    assert any(words[damage] in problem for problem in result.problems), result.problems


def test_there_must_be_something_to_copy(tmp_path):
    client = QdrantClient(path=str(tmp_path / "qdrant"))

    with pytest.raises(CopyError, match="no collection"):
        open_collection(client, "nothing")


def test_a_search_asks_a_server_for_exact_results_and_local_mode_for_nothing(indexed):
    source, _ = stores(indexed)

    assert source._search_params(VECTOR_NAME) is None
    assert source._search_params(SPARSE_NAME) is None
    server = ChunkStore.reader(
        QdrantClient(url="http://127.0.0.1:1", check_compatibility=False), "x"
    )
    assert server._search_params(VECTOR_NAME) == models.SearchParams(exact=True)
    # For words also the IDF of the live points, not of superseded versions.
    assert server._search_params(SPARSE_NAME) == models.SearchParams(
        exact=True, idf=models.IdfCorpusParams(corpus=models.Filter())
    )


def test_the_command_copies_verifies_and_says_so(indexed, monkeypatch):
    opened = cli.connect

    def connect(settings):
        if settings.qdrant_url:  # the "server" of the test is another folder
            return QdrantClient(path=str(indexed / "server"))
        return opened(settings)

    monkeypatch.setattr(cli, "connect", connect)
    monkeypatch.setattr(cli.QdrantClient, "get_collections", lambda self: None, raising=False)

    first = runner.invoke(app, ["copy-index"])
    again = runner.invoke(app, ["copy-index", "--verify-only"])

    assert first.exit_code == 0, first.output
    assert "The server holds the same index." in first.stdout
    assert again.exit_code == 0, again.output


def test_the_command_copies_the_documentation_as_well(indexed, monkeypatch):
    (indexed / "repo" / "README.md").write_bytes(b"# Guide\n\n## Install\n\nRun it.\n")
    assert runner.invoke(app, ["index"]).exit_code == 0
    opened = cli.connect

    def connect(settings):
        if settings.qdrant_url:  # the "server" of the test is another folder
            return QdrantClient(path=str(indexed / "server"))
        return opened(settings)

    monkeypatch.setattr(cli, "connect", connect)
    monkeypatch.setattr(cli.QdrantClient, "get_collections", lambda self: None, raising=False)

    result = runner.invoke(app, ["copy-index"])

    assert result.exit_code == 0, result.output
    assert "(test_chunks)" in result.stdout and "(test_chunks_docs)" in result.stdout


def test_the_command_needs_a_local_index_and_a_server_collection_to_verify(indexed, monkeypatch):
    missing = runner.invoke(app, ["copy-index", "--url", "http://127.0.0.1:1"])

    assert missing.exit_code == 2 and "cannot reach the Qdrant server" in missing.stderr

    monkeypatch.setenv("QDRANT_PATH", str(indexed / "nowhere"))
    nothing = runner.invoke(app, ["copy-index"])

    assert nothing.exit_code == 2 and "no local index" in nothing.stderr
