import json

import pytest
from index_helpers import APP, HELPERS, TESTS
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"

QUESTIONS = [
    {
        "id": "q1",
        "question": "Where is the function that lists the items defined?",
        "type": "definition",
        "expected_files": ["app/main.py"],
        "expected_symbols": ["app/main.py::read_items"],
    },
    {
        "id": "q2",
        "question": "How do the tests call the item reader and which files are involved?",
        "type": "multi_file",
        "expected_files": ["app/main.py", "tests/test_main.py"],
        "expected_symbols": ["tests/test_main.py::test_read_items"],
    },
]


@pytest.fixture
def golden(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    fake = FakeEmbedder(dim=DIM, model=MODEL)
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
    path = tmp_path / "golden.jsonl"
    path.write_text("\n".join(json.dumps(q) for q in QUESTIONS) + "\n", encoding="utf-8")
    return path


def test_the_report_is_printed_with_its_sections(golden):
    result = runner.invoke(app, ["eval-context", "--golden", str(golden)])

    assert result.exit_code == 0, result.output
    assert "## Summary" in result.stdout and "context recall" in result.stdout.lower()
    assert "## Which relations the graph is asked for" in result.stdout
    assert "question 2/2" in result.stderr


def test_the_report_can_be_written_to_a_file_and_a_second_run_is_the_same(golden, tmp_path):
    out = tmp_path / "reports" / "context.md"

    first = runner.invoke(app, ["eval-context", "--golden", str(golden), "-o", str(out)])
    text = out.read_text(encoding="utf-8")
    second = runner.invoke(app, ["eval-context", "--golden", str(golden), "-o", str(out)])

    assert first.exit_code == 0 and "Wrote" in first.stdout, first.output
    assert second.exit_code == 0 and out.read_text(encoding="utf-8") == text
    assert "## Which relations the graph is asked for" in text


def test_a_setting_asked_for_on_the_command_line_is_the_one_measured(golden):
    result = runner.invoke(
        app,
        [
            "eval-context",
            "--golden",
            str(golden),
            "--no-grids",
            "--per-result",
            "1",
            "--budget",
            "3000",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "3000" in result.stdout


@pytest.mark.parametrize("options", [["--seeds", "0"], ["--budget", "0"], ["--per-result", "-1"]])
def test_an_unusable_setting_is_refused(golden, options):
    result = runner.invoke(app, ["eval-context", "--golden", str(golden), *options])

    assert result.exit_code == 2


def test_a_missing_golden_file_or_graph_is_refused(golden, tmp_path):
    missing = runner.invoke(app, ["eval-context", "--golden", str(tmp_path / "nope.jsonl")])
    assert missing.exit_code == 2 and "is not a file" in missing.output
