import contextlib
import sqlite3

import pytest
from index_helpers import APP, HELPERS, TESTS
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))


@pytest.fixture
def embedder(monkeypatch) -> FakeEmbedder:
    fake = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
    return fake


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(source)
    return root


def run_index(repo, *options):
    return runner.invoke(app, ["index", *options], env={"REPO_PATH": str(repo)})


def qdrant_paths(tmp_path) -> set[str]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        points, _ = client.scroll("test_chunks", limit=10_000, with_payload=True)
        return {point.payload["file_path"] for point in points}
    finally:
        client.close()


def table_paths(db, query) -> set[str]:
    with contextlib.closing(sqlite3.connect(db)) as connection:
        return {row[0] for row in connection.execute(query)}


def test_dry_run_on_a_new_repository_counts_everything_and_creates_nothing(
    repo, tmp_path, monkeypatch
):
    def no_embedder(settings):
        raise AssertionError("a dry run must not make an embedder")

    monkeypatch.setattr(cli, "make_embedder", no_embedder)

    result = run_index(repo, "--dry-run")

    assert result.exit_code == 0, result.output
    assert "Dry run" in result.output and "nothing was changed" in result.output
    assert "files:   3 added, 0 changed, 0 deleted" in result.output
    assert " to add, 0 to update, 0 moved (payload only), 0 to delete, 0 unchanged" in result.output
    assert "graph:   would be made" in result.output
    assert not (tmp_path / "qdrant").exists()
    assert not (tmp_path / "manifest.sqlite").exists()
    assert not (tmp_path / "graph.sqlite").exists()


def test_dry_run_after_an_index_run_finds_nothing_to_do(repo, embedder):
    run_index(repo)
    calls = embedder.stats.calls

    result = run_index(repo, "--dry-run")

    assert result.exit_code == 0, result.output
    assert "0 to add, 0 to update, 0 moved (payload only), 0 to delete" in result.output
    assert "to embed: about 0 tokens in 0 chunks" in result.output
    assert "graph:   up to date" in result.output
    assert embedder.stats.calls == calls


def test_dry_run_reports_an_edit_and_a_deleted_file_without_acting_on_them(
    repo, tmp_path, embedder
):
    run_index(repo)
    (repo / "app" / "helpers.py").unlink()
    (repo / "app" / "main.py").write_bytes(APP.replace(b"[:limit]", b"[: limit + 1]"))
    calls = embedder.stats.calls

    result = run_index(repo, "--dry-run")

    assert result.exit_code == 0, result.output
    assert "files:   0 added, 1 changed, 1 deleted" in result.output
    assert "1 to update" in result.output and "1 to delete" in result.output
    assert "graph:   would be built again" in result.output
    assert embedder.stats.calls == calls
    assert "app/helpers.py" in qdrant_paths(tmp_path)  # nothing was removed
    assert "app/helpers.py" in table_paths(tmp_path / "manifest.sqlite", "SELECT path FROM chunks")


def test_a_second_run_makes_no_embedding_call(repo, embedder):
    run_index(repo)
    calls = embedder.stats.calls

    result = run_index(repo)

    assert result.exit_code == 0, result.output
    assert embedder.stats.calls == calls
    assert "embedded now:   0 (0 new, 0 changed)" in result.output
    assert "graph:   up to date" in result.output


def test_changing_one_function_embeds_only_what_it_touches(repo, embedder):
    run_index(repo)
    texts = embedder.stats.texts

    (repo / "app" / "main.py").write_bytes(APP.replace(b"[:limit]", b"[: limit + 1]"))
    result = run_index(repo)

    assert result.exit_code == 0, result.output
    assert "embedded now:   1 (0 new, 1 changed)" in result.output
    assert embedder.stats.texts == texts + 1


def test_a_deleted_file_leaves_no_trace(repo, tmp_path, embedder):
    run_index(repo)
    assert "app/helpers.py" in qdrant_paths(tmp_path)
    (repo / "app" / "helpers.py").unlink()

    result = run_index(repo)

    assert result.exit_code == 0, result.output
    assert "removed:        1" in result.output
    assert "app/helpers.py" not in qdrant_paths(tmp_path)
    assert "app/helpers.py" not in table_paths(
        tmp_path / "manifest.sqlite", "SELECT path FROM chunks"
    )
    assert "app/helpers.py" not in table_paths(tmp_path / "graph.sqlite", "SELECT path FROM files")
    assert "graph:   was built again" in result.output


def test_the_graph_holds_every_file_even_when_tests_are_left_out(repo, tmp_path, embedder):
    result = run_index(repo, "--no-tests")

    assert result.exit_code == 0, result.output
    assert "tests/test_main.py" not in qdrant_paths(tmp_path)
    assert "tests/test_main.py" in table_paths(tmp_path / "graph.sqlite", "SELECT path FROM files")


def test_no_graph_leaves_the_graph_alone(repo, tmp_path, embedder):
    result = run_index(repo, "--no-graph")

    assert result.exit_code == 0, result.output
    assert "graph:" not in result.output
    assert not (tmp_path / "graph.sqlite").exists()


def test_recreate_starts_the_manifest_over_too(repo, tmp_path, embedder):
    run_index(repo)
    (repo / "app" / "helpers.py").unlink()

    result = run_index(repo, "--recreate")

    assert result.exit_code == 0, result.output
    assert "already stored: 0" in result.output
    assert "app/helpers.py" not in table_paths(
        tmp_path / "manifest.sqlite", "SELECT path FROM chunks"
    )


def test_another_model_is_refused_with_the_way_out(repo, tmp_path, monkeypatch, embedder):
    run_index(repo)
    other = FakeEmbedder(dim=DIM, model="other-model")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: other)

    result = run_index(repo)

    assert result.exit_code == 2
    assert "--recreate" in result.output
