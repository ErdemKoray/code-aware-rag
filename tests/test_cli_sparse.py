import pytest
from index_helpers import APP, HELPERS, TESTS, build_dense_only, chunks_of, source_files
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.index.store import point_id

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"


def no_embedder(settings):
    raise AssertionError("the embedding service must not be touched")


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("REPO_PATH", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "hybrid")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM, model=MODEL))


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


@pytest.fixture
def indexed(repo):
    result = runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)})
    assert result.exit_code == 0, result.output


def sparse(*arguments):
    return runner.invoke(app, ["search", *arguments, "--sparse-only"])


# --- rag search --sparse-only --------------------------------------------------------------------


def test_a_sparse_search_finds_the_identifier(indexed, monkeypatch):
    monkeypatch.setattr(cli, "make_embedder", no_embedder)

    result = sparse("shout")

    assert result.exit_code == 0, result.output
    first = result.output.splitlines()[0].split()
    assert first[0] == "1" and first[2].startswith("app/helpers.py:") and "shout" in first


def test_a_sparse_search_needs_no_embedder_and_so_no_key(indexed, monkeypatch):
    monkeypatch.setattr(cli, "make_embedder", no_embedder)

    assert sparse("Router include").exit_code == 0


def test_a_sparse_search_takes_the_same_filters_as_the_dense_one(indexed):
    only_methods = sparse("include mount prefix path", "--kind", "method")
    no_tests = sparse("test read items", "--no-tests")
    with_tests = sparse("test read items")
    limited = sparse("items", "-n", "1")

    assert {line.split()[-1] for line in only_methods.output.splitlines()} == {"[method]"}
    assert "tests/test_main.py" in with_tests.output
    assert "tests/test_main.py" not in no_tests.output
    assert len(limited.output.splitlines()) == 1


def test_a_sparse_search_with_no_match_exits_with_one(indexed):
    result = sparse("zzyzx")

    assert result.exit_code == 1 and "No results." in result.output


def test_a_sparse_search_rejects_an_unknown_kind(indexed):
    result = sparse("items", "--kind", "banana")

    assert result.exit_code == 2 and "unknown kind 'banana'" in result.output


def test_both_channels_at_once_are_refused():
    result = runner.invoke(app, ["search", "items", "--dense-only", "--sparse-only"])

    assert result.exit_code == 2 and "at most one channel" in result.output


def test_a_sparse_search_without_an_index_says_to_index_first():
    result = sparse("items")

    assert result.exit_code == 2 and "rag index" in result.output


def test_a_sparse_search_in_a_collection_without_the_sparse_vector_says_how_to_copy_it(tmp_path):
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    build_dense_only(client, "hybrid", chunks_of(source_files()), DIM, MODEL)
    client.close()

    result = sparse("items")

    assert result.exit_code == 2 and "migrate-sparse" in result.output


# --- rag migrate-sparse --------------------------------------------------------------------------


@pytest.fixture
def old(tmp_path, monkeypatch):
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    build_dense_only(client, "chunks", chunks_of(source_files()), DIM, MODEL)
    client.close()
    monkeypatch.setattr(cli, "make_embedder", no_embedder)


def migrate(repo, *options):
    return runner.invoke(app, ["migrate-sparse", *options], env={"REPO_PATH": str(repo)})


def test_migrate_copies_checks_and_never_touches_the_embedder(old, repo):
    result = migrate(repo)

    assert result.exit_code == 0, result.output
    assert "'chunks' -> 'hybrid'" in result.output
    assert "points copied" in result.output
    assert "The copy is faithful." in result.output
    assert sparse("shout").exit_code == 0


def test_the_copy_answers_a_search_like_a_collection_indexed_with_both(old, repo):
    migrate(repo)

    first = sparse("shout").output.splitlines()[0]

    assert "app/helpers.py" in first and "shout" in first


def test_verify_only_checks_an_existing_copy_without_copying(old, repo):
    migrate(repo)

    result = migrate(repo, "--verify-only")

    assert result.exit_code == 0 and "points copied" not in result.output
    assert "The copy is faithful." in result.output


def test_verify_only_without_a_copy_is_an_error(old, repo):
    result = migrate(repo, "--verify-only")

    assert result.exit_code == 2 and "no collection 'hybrid'" in result.output


def test_a_broken_copy_is_reported_and_exits_with_one(old, repo, tmp_path):
    migrate(repo)
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    client.set_payload(
        "hybrid", payload={"start_line": 999}, points=[point_id(chunks_of(source_files())[0].id)]
    )
    client.close()

    result = migrate(repo, "--verify-only")

    assert result.exit_code == 1
    assert "PROBLEM" in result.output and "payload differs" in result.output
    assert "not faithful" in result.output


def test_migrate_refuses_a_source_that_is_not_this_repository(old, repo):
    (repo / "app" / "main.py").write_bytes(APP + b"\nEXTRA = 1\n")

    result = migrate(repo)

    assert result.exit_code == 1 and "made from another text" in result.output


def test_migrate_with_no_tests_when_the_source_has_them_is_refused(old, repo):
    result = migrate(repo, "--no-tests")

    assert result.exit_code == 1 and "not wanted" in result.output


def test_migrate_without_the_source_says_so(repo):
    result = migrate(repo)

    assert result.exit_code == 1 and "no collection 'chunks'" in result.output


def test_migrate_needs_two_different_collections(old, repo):
    result = migrate(repo, "--target", "chunks")

    assert result.exit_code == 2 and "same collection" in result.output


def test_migrate_needs_a_repository(old, tmp_path):
    result = runner.invoke(app, ["migrate-sparse"], env={"REPO_PATH": str(tmp_path / "none")})

    assert result.exit_code == 2 and "not a directory" in result.output
