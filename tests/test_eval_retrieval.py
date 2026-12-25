import json

import pytest
from index_helpers import APP, HELPERS, TESTS
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.eval.golden import GoldenQuestion, LineRange, QuestionType
from coderag.eval.retrieval import evaluate_dense, judge, render_dense_report
from coderag.index.pipeline import index_chunks, select_chunks
from coderag.index.store import ChunkStore, Hit

runner = CliRunner()
DIM = 8


def hit(path: str, name: str | None, start: int = 1, end: int = 5, score: float = 0.5) -> Hit:
    return Hit(score, f"{path}-{name}", path, name, "function", start, end, False, "text")


def question(**changes) -> GoldenQuestion:
    values = {
        "id": "q1",
        "question": "Where is the function that lists the items?",
        "type": QuestionType.DEFINITION,
        "expected_files": ("app/main.py",),
        "expected_symbols": ("app/main.py::read_items",),
    }
    return GoldenQuestion(**{**values, **changes})


def test_judge_ranks_the_first_chunk_of_an_expected_file():
    result = judge(question(), [hit("x.py", "a"), hit("y.py", "b"), hit("app/main.py", "c")])

    assert (result.file_rank, result.files_found, result.found) == (3, 1, True)


def test_judge_reports_a_question_without_the_expected_file_as_not_found():
    result = judge(question(), [hit("x.py", "a")])

    assert (result.file_rank, result.files_found, result.found) == (None, 0, False)
    assert result.place_rank is None


def test_judge_counts_each_expected_file_once():
    wanted = question(
        type=QuestionType.MULTI_FILE,
        expected_files=("a.py", "b.py"),
        expected_symbols=("a.py::f",),
    )

    result = judge(wanted, [hit("a.py", "f"), hit("a.py", "g"), hit("c.py", "h")])

    assert (result.file_rank, result.files_found) == (1, 1)


def test_judge_ranks_each_expected_file_apart():
    wanted = question(
        type=QuestionType.MULTI_FILE,
        expected_files=("a.py", "b.py", "c.py"),
        expected_symbols=("a.py::f",),
    )

    result = judge(wanted, [hit("b.py", "x"), hit("a.py", "f"), hit("b.py", "y"), hit("a.py", "g")])

    assert result.file_ranks == (2, 1, None)  # in the order of expected_files


def test_the_place_is_found_by_line_overlap_when_the_question_has_lines():
    wanted = question(expected_lines=(LineRange(file="app/main.py", start=10, end=20),))

    result = judge(
        wanted,
        [hit("app/main.py", "read_items", 1, 9), hit("app/main.py", "other", 20, 30)],
    )

    assert (result.file_rank, result.place_rank) == (1, 2)


def test_the_place_is_found_by_symbol_when_the_question_has_no_lines():
    result = judge(question(), [hit("app/main.py", "other"), hit("app/main.py", "read_items")])

    assert result.place_rank == 2


def test_a_module_chunk_is_never_an_expected_symbol():
    assert judge(question(), [hit("app/main.py", None)]).place_rank is None


@pytest.fixture
def indexed(tmp_path):
    from index_helpers import source_files

    client = QdrantClient(path=str(tmp_path / "qdrant"))
    store = ChunkStore(client, "test_chunks", DIM, "fake-embedder")
    store.ensure()
    embedder = FakeEmbedder(dim=DIM)
    index_chunks(select_chunks(source_files()), embedder, store)
    yield embedder, store
    client.close()


def test_evaluate_dense_asks_every_question_and_reports_progress(indexed):
    embedder, store = indexed
    questions = [question(), question(id="q2", question="Which helper shouts a text out loud?")]
    seen = []
    calls_before = embedder.stats.calls

    results = evaluate_dense(
        questions, embedder, store, k=4, on_question=lambda n, total: seen.append((n, total))
    )

    assert [r.question.id for r in results] == ["q1", "q2"]
    assert all(len(r.hits) == 4 for r in results)
    assert seen == [(1, 2), (2, 2)]
    assert embedder.stats.calls - calls_before == 2  # one query embedding per question


def test_the_report_has_summary_rows_and_the_hits(indexed):
    embedder, store = indexed
    questions = [
        question(),
        question(
            id="q2",
            question="Which helper shouts a text out loud?",
            expected_files=("nowhere.py",),
            expected_symbols=("nowhere.py::missing",),
        ),
    ]
    results = evaluate_dense(questions, embedder, store, k=3)

    report = render_dense_report(results, "fake-embedder", "repo-1", store.count(), k=3)

    assert report.startswith("# Dense retrieval baseline")
    assert "Embedding model: `fake-embedder`" in report and "`repo-1`" in report
    assert "| Expected file in top 3 |" in report
    assert "| Expected file in top 1 |" in report
    assert "| q1 | definition |" in report and "| q2 | definition | - |" in report
    assert "### q2: NOT found in top 3" in report
    assert "app/main.py:" in report
    assert report.endswith("\n") and "\r" not in report


def test_the_summary_counts_are_right():
    results = [
        judge(question(id="a"), [hit("app/main.py", "x")]),
        judge(question(id="b"), [hit("z.py", "x"), hit("app/main.py", "x")]),
        judge(question(id="c"), [hit("z.py", "x")]),
    ]

    report = render_dense_report(results, "m", "r", 10, k=5)

    assert "| Expected file in top 1 | 1/3 (33%) |" in report
    assert "| Expected file in top 5 | 2/3 (67%) |" in report
    assert "| Mean reciprocal rank of the first expected file | 0.500 |" in report


# --- the command -----------------------------------------------------------------------------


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
    golden = tmp_path / "golden.jsonl"
    golden.write_text(
        json.dumps(
            {
                "id": "g1",
                "question": "Where is the function that lists the items?",
                "type": "definition",
                "expected_files": ["app/main.py"],
                "expected_symbols": ["app/main.py::read_items"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return repo, golden


def test_eval_dense_writes_the_report(command_setup, tmp_path):
    repo, golden = command_setup
    runner.invoke(app, ["index", "--repo", str(repo)])
    out = tmp_path / "out" / "dense.md"

    result = runner.invoke(
        app, ["eval-dense", "--golden", str(golden), "--repo", str(repo), "-o", str(out)]
    )

    assert result.exit_code == 0, result.output
    assert "expected file in the top 10 for" in result.output
    assert out.read_text(encoding="utf-8").startswith("# Dense retrieval baseline")


def test_eval_dense_prints_the_report_without_output(command_setup):
    repo, golden = command_setup
    runner.invoke(app, ["index", "--repo", str(repo)])

    result = runner.invoke(app, ["eval-dense", "--golden", str(golden), "--repo", str(repo)])

    assert result.exit_code == 0 and "## Summary" in result.output


def test_eval_dense_needs_an_index(command_setup):
    repo, golden = command_setup

    result = runner.invoke(app, ["eval-dense", "--golden", str(golden), "--repo", str(repo)])

    assert result.exit_code == 2 and "rag index" in result.output


def test_eval_dense_rejects_a_missing_or_broken_golden_file(command_setup, tmp_path):
    repo, _ = command_setup
    broken = tmp_path / "broken.jsonl"
    broken.write_text("not json\n", encoding="utf-8")

    missing = runner.invoke(app, ["eval-dense", "--golden", str(tmp_path / "none.jsonl")])
    bad = runner.invoke(app, ["eval-dense", "--golden", str(broken), "--repo", str(repo)])

    assert missing.exit_code == 2 and "is not a file" in missing.output
    assert bad.exit_code == 2 and "not valid JSON" in bad.output
