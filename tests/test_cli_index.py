import re

import pytest
from index_helpers import APP, HELPERS, TESTS
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app, format_hits
from coderag.config import MissingSettingError
from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder
from coderag.index.store import Hit

runner = CliRunner()
DIM = 8


class BrokenEmbedder(FakeEmbedder):
    def embed_documents(self, texts):
        raise EmbeddingError("rate limit")


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("REPO_PATH", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM))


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


def stored(tmp_path) -> int:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        return client.count("test_chunks", exact=True).count
    finally:
        client.close()


def run_index(repo, *options):
    return runner.invoke(app, ["index", *options], env={"REPO_PATH": str(repo)})


def test_index_stores_every_chunk_and_reports_the_run(repo, tmp_path):
    result = run_index(repo)

    assert result.exit_code == 0, result.output
    count = stored(tmp_path)
    assert count > 0
    assert f"Indexed {count} chunks" in result.output
    assert f"embedded now:   {count}" in result.output
    assert f"points stored:  {count}" in result.output
    assert f"{count}/{count} chunks stored" in result.output


def test_a_second_index_run_embeds_nothing(repo, tmp_path):
    run_index(repo)
    count = stored(tmp_path)

    result = run_index(repo)

    assert result.exit_code == 0
    assert f"already stored: {count}" in result.output
    assert "embedded now:   0" in result.output
    assert stored(tmp_path) == count


def test_no_tests_leaves_the_test_chunks_out(repo, tmp_path):
    run_index(repo)
    every = stored(tmp_path)

    result = run_index(repo, "--no-tests")

    assert result.exit_code == 0 and "tests left out" in result.output
    assert 0 < stored(tmp_path) < every


def test_recreate_starts_the_collection_over(repo, tmp_path):
    run_index(repo)

    result = run_index(repo, "--recreate")

    assert result.exit_code == 0
    assert "already stored: 0" in result.output


def test_a_failed_embedding_says_how_to_continue(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "make_embedder", lambda settings: BrokenEmbedder(dim=DIM))

    result = run_index(repo)

    assert result.exit_code == 1
    assert "rate limit" in result.output and "run the command again" in result.output


def test_ctrl_c_keeps_what_was_stored_and_says_how_to_continue(repo, tmp_path, monkeypatch):
    class Interrupted(FakeEmbedder):
        def embed_documents(self, texts):
            raise KeyboardInterrupt

    monkeypatch.setattr(cli, "make_embedder", lambda settings: Interrupted(dim=DIM))

    result = run_index(repo)

    assert result.exit_code == 130
    assert "Interrupted" in result.output and "run the command again" in result.output
    assert stored(tmp_path) == 0  # the lock is released: the index can be opened again


def test_index_of_a_missing_folder_is_an_error(tmp_path):
    result = run_index(tmp_path / "nowhere")

    assert result.exit_code == 2 and "is not a directory" in result.output


def test_index_without_a_key_says_so(repo, monkeypatch):
    def refuse(settings):
        raise MissingSettingError("VOYAGE_API_KEY is not set; add it to .env")

    monkeypatch.setattr(cli, "make_embedder", refuse)

    result = run_index(repo)

    assert result.exit_code == 2 and "VOYAGE_API_KEY is not set" in result.output


def test_a_changed_embedder_dimension_needs_recreate(repo, monkeypatch):
    run_index(repo)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM * 2))

    result = run_index(repo)

    assert result.exit_code == 2 and "--recreate" in result.output


def test_an_index_in_use_by_another_process_is_explained(repo, tmp_path):
    holder = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        result = run_index(repo)
    finally:
        holder.close()

    assert result.exit_code == 2 and "in use by another process" in result.output


# --- search ----------------------------------------------------------------------------------


def test_search_lists_results_with_place_name_kind_and_score(repo):
    run_index(repo)

    result = runner.invoke(app, ["search", "list the items read_items limit", "--dense-only"])

    assert result.exit_code == 0, result.output
    first = result.output.splitlines()[0].split()
    assert first[0] == "1" and 0 < float(first[1]) <= 1.0
    assert first[2].startswith("app/main.py:") and first[3] == "read_items"
    assert first[4] == "[function]"


def test_search_limits_the_number_of_results(repo):
    run_index(repo)

    result = runner.invoke(app, ["search", "items", "--dense-only", "-n", "2"])

    assert len(result.output.strip().splitlines()) == 2


def test_search_filters_by_kind(repo):
    run_index(repo)

    result = runner.invoke(app, ["search", "items", "--dense-only", "--kind", "method"])

    lines = result.output.strip().splitlines()
    assert result.exit_code == 0 and lines
    assert all(line.endswith("[method]") for line in lines)


def test_search_can_leave_the_tests_out(repo):
    run_index(repo)
    with_tests = runner.invoke(app, ["search", "test read items", "--dense-only"])
    without = runner.invoke(app, ["search", "test read items", "--dense-only", "--no-tests"])

    assert "tests/test_main.py" in with_tests.output
    assert "tests/test_main.py" not in without.output


def test_search_is_hybrid_by_default_and_embeds_the_query_once(repo, monkeypatch):
    run_index(repo)
    fake = FakeEmbedder(dim=DIM)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)

    result = runner.invoke(app, ["search", "list the items read_items limit"])

    assert result.exit_code == 0, result.output
    assert "app/main.py" in result.output and "read_items" in result.output
    assert fake.stats.calls == 1  # the sparse channel sends nothing


def test_search_debug_shows_the_rank_each_channel_gave(repo):
    run_index(repo)

    result = runner.invoke(app, ["search", "read_items", "--debug"])

    assert result.exit_code == 0, result.output
    header, *rows = result.output.strip().splitlines()
    assert "fused" in header and "dense" in header and "sparse" in header
    first = rows[0]
    assert "read_items" in first
    # a rank, then its score, for each of the two channels that found it
    assert len(re.findall(r"\d+ \(\d+\.\d+\)", first)) == 2


def test_search_hybrid_honours_kind_tests_and_limit(repo):
    run_index(repo)

    kinds = runner.invoke(app, ["search", "items", "--kind", "method"])
    no_tests = runner.invoke(app, ["search", "test read items", "--no-tests"])
    limited = runner.invoke(app, ["search", "items", "-n", "2"])

    assert kinds.exit_code == 0 and "[function]" not in kinds.output
    assert "tests/test_main.py" not in no_tests.output
    assert len(limited.output.strip().splitlines()) == 2


def test_search_refuses_two_channels_and_a_debug_view_of_one(repo):
    both = runner.invoke(app, ["search", "items", "--dense-only", "--sparse-only"])
    single = runner.invoke(app, ["search", "items", "--sparse-only", "--debug"])

    assert both.exit_code == 2 and "at most one channel" in both.output
    assert single.exit_code == 2 and "--debug" in single.output


def test_search_rejects_an_unknown_kind(repo):
    result = runner.invoke(app, ["search", "items", "--dense-only", "--kind", "banana"])

    assert result.exit_code == 2 and "unknown kind 'banana'" in result.output


def test_search_without_an_index_says_to_index_first():
    result = runner.invoke(app, ["search", "items", "--dense-only"])

    assert result.exit_code == 2 and "rag index" in result.output


def test_search_with_no_match_exits_with_one(repo):
    run_index(repo)

    result = runner.invoke(app, ["search", "items", "--dense-only", "--kind", "class_block"])

    assert result.exit_code == 1 and "No results." in result.output


def test_format_hits_shows_a_module_chunk_as_module():
    hit = Hit(0.5, "id", "a.py", None, "module", 1, 9, False, "text")

    assert format_hits([hit]) == "  1  0.5000  a.py:1-9  <module>  [module]"


def test_index_makes_the_sparse_vectors_and_keeps_the_average_length(repo, tmp_path):
    from coderag.embed.text import embedding_text
    from coderag.graph.build import read_repository
    from coderag.index.pipeline import select_chunks
    from coderag.index.sparse import average_length
    from coderag.index.store import AVERAGE_LENGTH_KEY, SPARSE_NAME

    run_index(repo)
    files = read_repository(repo, 500_000, 4_000)
    wanted = average_length(embedding_text(c) for c in select_chunks(files))

    client = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        info = client.get_collection("test_chunks")
        record = client.scroll("test_chunks", limit=1, with_vectors=True)[0][0]
    finally:
        client.close()
    assert info.config.metadata[AVERAGE_LENGTH_KEY] == pytest.approx(wanted)
    assert SPARSE_NAME in info.config.params.sparse_vectors
    assert len(record.vector[SPARSE_NAME].indices) > 0
