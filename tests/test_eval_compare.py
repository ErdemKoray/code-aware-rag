import json
from pathlib import Path

import pytest
from index_helpers import APP, HELPERS, TESTS, source_files
from qdrant_client import QdrantClient
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.eval.compare import (
    Outcome,
    outcome_of,
    parse_outcomes,
    read_queries,
    render_comparison_report,
    render_side_by_side,
    summary_rows,
)
from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.retrieval import evaluate_sparse, judge, render_dense_report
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


# --- reading the dense report ------------------------------------------------------------------


def test_the_outcomes_of_the_real_dense_report_are_read():
    outcomes = parse_outcomes((ROOT / "reports" / "dense-baseline.md").read_text(encoding="utf-8"))

    assert [o.id for o in outcomes] == [f"g{n:02d}" for n in range(1, 16)]
    by_id = {o.id: o for o in outcomes}
    assert by_id["g03"] == Outcome("g03", "definition", 6, 1, 1, 6)
    assert by_id["g08"] == Outcome("g08", "flow", None, 0, 4, None)
    assert by_id["g09"] == Outcome("g09", "flow", 1, 1, 3, None)


def test_the_measures_computed_from_the_outcomes_are_the_ones_the_dense_report_states():
    text = (ROOT / "reports" / "dense-baseline.md").read_text(encoding="utf-8")
    stated = {
        cells[0]: cells[1]
        for line in text.split("### By question type")[0].splitlines()
        if line.startswith("| ")
        and len(cells := [c.strip() for c in line.strip("|").split("|")]) == 2
    }

    for label, value in summary_rows(parse_outcomes(text)):
        assert stated[label] == value


def test_the_outcomes_of_a_rendered_report_are_the_outcomes_of_its_results():
    results = [
        judge(question(id="a"), [hit("app/main.py", "read_items")]),
        judge(question(id="b"), [hit("z.py", "x"), hit("app/main.py", "x")]),
        judge(
            question(id="c", expected_files=("a.py", "b.py"), expected_symbols=("a.py::f",)),
            [hit("z.py", "x")],
        ),
    ]

    report = render_dense_report(results, "m", "r", 10)

    assert parse_outcomes(report) == [outcome_of(r) for r in results]


def test_a_report_without_the_table_is_an_error():
    with pytest.raises(ValueError, match="no table"):
        parse_outcomes("# Something else\n\nnothing here\n")


# --- the comparison ----------------------------------------------------------------------------


def results_and_dense():
    sparse = [
        judge(question(id="a"), [hit("app/main.py", "x")]),  # sparse finds it
        judge(question(id="b"), [hit("z.py", "x")]),  # sparse does not
        judge(question(id="c"), [hit("z.py", "x")]),  # neither finds it
        judge(question(id="d"), [hit("z.py", "x"), hit("app/main.py", "x")]),  # both
    ]
    dense = [
        Outcome("a", "definition", None, 0, 1, None),
        Outcome("b", "definition", 2, 1, 1, 2),
        Outcome("c", "definition", None, 0, 1, None),
        Outcome("d", "definition", 1, 1, 1, 1),
    ]
    return sparse, dense


def render(sparse, dense, **changes) -> str:
    values = {
        "revision": "repo-1",
        "collection": "hybrid",
        "points": 12,
        "average_length": 123.4,
        "k": 5,
    }
    return render_comparison_report(sparse, dense, **{**values, **changes})


def test_the_comparison_has_the_two_channels_side_by_side():
    report = render(*results_and_dense())

    assert report.startswith("# Sparse retrieval baseline, beside the dense one")
    assert "| Measure | Dense (S08) | Sparse |" in report
    assert "| Expected file in top 5 | 2/4 (50%) | 2/4 (50%) |" in report
    assert "| Expected file in top 1 | 1/4 (25%) | 1/4 (25%) |" in report
    assert "`repo-1`" in report and "Collection `hybrid`: 12 points" in report
    assert "average document length of 123.4 tokens" in report


def test_the_comparison_says_where_the_channels_differ():
    report = render(*results_and_dense())

    assert "- Found by dense only: b" in report
    assert "- Found by sparse only: a" in report
    assert "- Found by neither: c" in report
    assert "Expected file in top 5 of at least one of the two | 3/4 (75%)" in report


def test_the_comparison_lists_the_questions_with_both_ranks():
    report = render(*results_and_dense())

    assert "| a | definition | - | 1 | 0/1 | 1/1 | - | - |" in report
    assert "| b | definition | 2 | - | 1/1 | 0/1 | 2 | - |" in report


def test_the_comparison_counts_by_question_type():
    sparse = [judge(question(id="a", type=QuestionType.FLOW), [hit("app/main.py", "x")])]
    dense = [Outcome("a", "flow", None, 0, 1, None)]

    report = render(sparse, dense)

    assert "| flow | 1 | 0 | 1 |" in report


def test_the_comparison_ends_with_the_sparse_hits():
    report = render(*results_and_dense())

    assert "### a: expected file at rank 1" in report
    assert "### b: NOT found in top 5" in report
    assert report.endswith("\n") and "\r" not in report


def test_the_comparison_needs_the_same_questions_on_both_sides():
    sparse, dense = results_and_dense()

    with pytest.raises(ValueError, match="same ids"):
        render(sparse, dense[:3])
    with pytest.raises(ValueError, match="same ids"):
        render(sparse, [*dense[:3], Outcome("zzz", "definition", 1, 1, 1, 1)])


def test_the_dense_column_keeps_the_order_of_the_questions():
    sparse, dense = results_and_dense()

    assert render(sparse, list(reversed(dense))) == render(sparse, dense)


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


def test_evaluate_sparse_asks_every_question_and_reports_progress(indexed):
    questions = [question(), question(id="q2", question="Which helper shout the text out loud?")]
    seen = []

    results = evaluate_sparse(
        questions, indexed, k=4, on_question=lambda n, total: seen.append((n, total))
    )

    assert [r.question.id for r in results] == ["q1", "q2"]
    assert results[0].found and results[0].file_rank == 1  # "items", "function" are in main.py
    assert seen == [(1, 2), (2, 2)]
    assert all(len(r.hits) <= 4 for r in results)


# --- the commands -------------------------------------------------------------------------------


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
    dense = tmp_path / "dense.md"
    dense.write_text(
        "| Id | Type | File rank | Files | Place rank | Question |\n"
        "|---|---|---:|---:|---:|---|\n"
        "| g1 | definition | 2 | 1/1 | 2 | Where is the function that lists the items? |\n",
        encoding="utf-8",
    )
    queries = tmp_path / "queries.txt"
    queries.write_text("read_items\nshout\n", encoding="utf-8")
    runner.invoke(app, ["index", "--repo", str(repo)])
    monkeypatch.setattr(cli, "make_embedder", no_embedder)
    return repo, golden, dense, queries


def test_eval_sparse_writes_the_comparison_without_the_embedder(command_setup, tmp_path):
    repo, golden, dense, _ = command_setup
    out = tmp_path / "out" / "sparse.md"

    result = runner.invoke(
        app,
        [
            "eval-sparse",
            "--golden",
            str(golden),
            "--repo",
            str(repo),
            "--dense-report",
            str(dense),
            "-o",
            str(out),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "expected file in the top 10 for 1/1 (sparse)" in result.output
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# Sparse retrieval baseline, beside the dense one")
    assert "| g1 | definition | 2 | 1 |" in text


def test_eval_sparse_prints_the_report_without_output(command_setup):
    repo, golden, dense, _ = command_setup

    result = runner.invoke(
        app,
        ["eval-sparse", "--golden", str(golden), "--repo", str(repo), "--dense-report", str(dense)],
    )

    assert result.exit_code == 0 and "### Where the two differ" in result.output


def test_eval_sparse_needs_an_index(command_setup, tmp_path):
    repo, golden, dense, _ = command_setup
    elsewhere = tmp_path / "other"
    cli_args = ["eval-sparse", "--golden", str(golden), "--dense-report", str(dense)]

    result = runner.invoke(app, cli_args, env={"QDRANT_PATH": str(elsewhere)})

    assert result.exit_code == 2 and "rag index" in result.output


def test_eval_sparse_rejects_a_missing_dense_report_or_a_different_question_set(
    command_setup, tmp_path
):
    repo, golden, dense, _ = command_setup
    other = tmp_path / "other.md"
    other.write_text(
        dense.read_text(encoding="utf-8").replace("| g1 |", "| g9 |"), encoding="utf-8"
    )
    base = ["eval-sparse", "--golden", str(golden), "--repo", str(repo)]

    missing = runner.invoke(app, [*base, "--dense-report", str(tmp_path / "none.md")])
    different = runner.invoke(app, [*base, "--dense-report", str(other)])

    assert missing.exit_code == 2 and "is not a file" in missing.output
    assert different.exit_code == 2 and "same ids" in different.output


def test_compare_queries_fills_in_only_the_sparse_column_by_default(command_setup, tmp_path):
    _, _, _, queries = command_setup
    out = tmp_path / "queries.md"

    result = runner.invoke(app, ["compare-queries", "--queries", str(queries), "-o", str(out)])

    assert result.exit_code == 0, result.output
    text = out.read_text(encoding="utf-8")
    assert "## `read_items`" in text and "## `shout`" in text
    assert "not run" in text and "app/helpers.py" in text


def test_compare_queries_with_dense_asks_the_embedder(command_setup, monkeypatch):
    _, _, _, queries = command_setup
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
