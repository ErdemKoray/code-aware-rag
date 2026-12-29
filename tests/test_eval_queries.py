from pathlib import Path

import pytest
from index_helpers import APP, HELPERS, TESTS, source_files
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.queries import read_queries, render_side_by_side
from coderag.eval.retrieval import evaluate
from coderag.index.pipeline import index_chunks, select_chunks
from coderag.index.store import ChunkStore, Hit

runner = CliRunner()
DIM = 8
ROOT = Path(__file__).resolve().parent.parent


def hit(path: str, name: str | None, start: int = 1, end: int = 5, is_test: bool = False) -> Hit:
    return Hit(0.5, f"{path}-{name}", path, name, "function", start, end, is_test, "text")


def question(**changes) -> GoldenQuestion:
    values = {
        "id": "q1",
        "question": "Where is the function that lists the items?",
        "type": QuestionType.DEFINITION,
        "expected_files": ("app/main.py",),
        "expected_symbols": ("app/main.py::read_items",),
    }
    return GoldenQuestion(**{**values, **changes})


# --- the queries side by side -------------------------------------------------------------------


def test_queries_are_one_per_line_without_blanks_and_comments():
    assert read_queries("# note\n\nOAuth2PasswordBearer\n  add_api_route  \n#x\n") == [
        "OAuth2PasswordBearer",
        "add_api_route",
    ]


def test_the_identifier_query_file_has_five_queries():
    queries = read_queries((ROOT / "eval" / "identifier_queries.txt").read_text(encoding="utf-8"))

    assert len(queries) == 5 and len(set(queries)) == 5


def test_side_by_side_puts_the_two_channels_in_two_columns():
    dense = [[hit("a.py", "f", 1, 3), hit("b.py", None, 4, 9)]]
    sparse = [[hit("c.py", "g", 5, 8, is_test=True)]]

    report = render_side_by_side(["Query"], sparse, dense, limit=3)

    assert "## `Query`" in report and "| Rank | Dense | Sparse |" in report
    assert "| 1 | `a.py:1-3` f [function] | `c.py:5-8` g [function] (test) |" in report
    assert "| 2 | `b.py:4-9` <module> [function] |  |" in report
    assert "| 3 |  |  |" in report
    assert "not filled in" not in report


def test_side_by_side_without_the_dense_channel_says_why():
    report = render_side_by_side(["Query"], [[hit("c.py", "g")]], None, limit=1)

    assert "The dense column was not filled in" in report and "--with-dense" in report
    assert "| 1 | not run | `c.py:1-5` g [function] |" in report


# --- the sparse channel on a real (small) index --------------------------------------------------


@pytest.fixture
def indexed(tmp_path):
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    store = ChunkStore(client, "test_chunks", DIM, "fake-embedder")
    store.ensure()
    index_chunks(select_chunks(source_files()), FakeEmbedder(dim=DIM), store)
    yield store
    client.close()


def test_evaluate_asks_the_sparse_channel_every_question_and_reports_progress(indexed):
    questions = [question(), question(id="q2", question="Which helper shout the text out loud?")]
    seen = []

    results = evaluate(
        questions,
        lambda text: indexed.search_sparse(text, limit=4),
        on_question=lambda n, total: seen.append((n, total)),
    )

    assert [r.question.id for r in results] == ["q1", "q2"]
    assert results[0].found and results[0].file_rank == 1  # "items", "function" are in main.py
    assert seen == [(1, 2), (2, 2)]
    assert all(len(r.hits) <= 4 for r in results)


# --- the command -------------------------------------------------------------------------------


def no_embedder(settings):
    raise AssertionError("the embedding service must not be touched")


@pytest.fixture
def command_setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM))
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    queries = tmp_path / "queries.txt"
    queries.write_text("read_items\nshout\n", encoding="utf-8")
    runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)})
    monkeypatch.setattr(cli, "make_embedder", no_embedder)
    return repo, queries


def test_compare_queries_fills_in_only_the_sparse_column_by_default(command_setup, tmp_path):
    _, queries = command_setup
    out = tmp_path / "queries.md"

    result = runner.invoke(app, ["compare-queries", "--queries", str(queries), "-o", str(out)])

    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    assert "## `read_items`" in text and "## `shout`" in text
    assert "not run" in text and "app/helpers.py" in text


def test_compare_queries_with_dense_asks_the_embedder(command_setup, monkeypatch):
    _, queries = command_setup
    embedder = FakeEmbedder(dim=DIM)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: embedder)

    result = runner.invoke(app, ["compare-queries", "--queries", str(queries), "--with-dense"])

    assert result.exit_code == 0, result.output
    assert "not run" not in result.output and "not filled in" not in result.output
    assert embedder.stats.calls == 2  # one query embedding per query


def test_compare_queries_rejects_a_missing_or_empty_file(command_setup, tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("# only a comment\n", encoding="utf-8")

    missing = runner.invoke(app, ["compare-queries", "--queries", str(tmp_path / "none.txt")])
    nothing = runner.invoke(app, ["compare-queries", "--queries", str(empty)])

    assert missing.exit_code == 2 and "is not a file" in missing.output
    assert nothing.exit_code == 2 and "has no queries" in nothing.output
