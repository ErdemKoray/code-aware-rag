import pytest
from index_helpers import APP, HELPERS, TESTS
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.embed.tokens import budget_tokens

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"


@pytest.fixture
def setup(monkeypatch, tmp_path):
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
    return fake


def ask(*options: str, query: str = "list the items read_items"):
    return runner.invoke(app, ["context", query, *options])


def test_the_context_is_printed_with_a_header_for_every_block(setup):
    result = ask()

    assert result.exit_code == 0, result.output
    blocks = [line for line in result.stdout.splitlines() if line.startswith("### ")]
    assert blocks and all(":" in block and "-" in block for block in blocks)
    assert "def read_items" in result.stdout
    assert "search result 1" in result.stdout


def test_what_is_printed_is_what_would_be_sent_and_the_summary_goes_elsewhere(setup):
    result = ask()

    assert "tokens" in result.stderr and "blocks from" in result.stderr
    assert "tokens" not in result.stdout.splitlines()[-1]
    assert result.stdout.startswith("### ")


def test_the_graph_adds_the_callers_of_a_result_and_no_expand_does_not(setup):
    with_graph = ask("--seeds", "1", "--fill", "0")
    without = ask("--seeds", "1", "--fill", "0", "--no-expand")

    assert "caller of app/main.py::read_items" in with_graph.stdout
    assert "tests/test_main.py" in with_graph.stdout
    assert "caller of" not in without.stdout and "tests/test_main.py" not in without.stdout


def test_the_per_result_limit_is_applied(setup):
    one = ask("--seeds", "1", "--per-result", "1")
    none = ask("--seeds", "1", "--per-result", "0")

    assert one.stdout.count("(result 1)") == 1
    assert "(result 1)" not in none.stdout


def test_further_results_fill_the_room_left_unless_turned_off(setup):
    alone = ask("--seeds", "1", "--no-expand", "--fill", "0")
    filled = ask("--seeds", "1", "--no-expand")

    assert "search result 2" not in alone.stdout
    assert "search result 2" in filled.stdout and len(filled.stdout) > len(alone.stdout)
    assert ask("--fill", "-1").exit_code == 2


def test_the_budget_is_never_exceeded(setup):
    for budget in (30, 60, 120, 250, 1000):
        result = ask("--budget", str(budget), "--no-numbered")

        if result.exit_code == 0:
            assert budget_tokens(result.stdout) <= budget
        else:
            assert "No results" in result.stderr  # nothing fitted


def test_the_options_are_checked(setup):
    assert ask("--budget", "0").exit_code == 2
    assert ask("--seeds", "0").exit_code == 2
    assert ask("--per-result", "-1").exit_code == 2


def test_a_missing_graph_is_reported(setup, tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "nowhere.sqlite"))

    result = ask()

    assert result.exit_code == 2 and "there is no graph" in result.stderr


def test_the_same_question_gives_the_same_context(setup):
    assert ask().stdout == ask().stdout


def test_the_context_is_printed_with_line_numbers_as_the_model_gets_it(setup):
    numbered = ask("--seeds", "1")
    plain = ask("--seeds", "1", "--no-numbered")

    assert numbered.exit_code == 0 and plain.exit_code == 0
    code = [line for line in numbered.stdout.splitlines() if "| " in line[:8]]
    assert code and all(line.split("|")[0].strip().isdigit() for line in code)
    assert "with line numbers" in numbered.stderr
    assert "|" not in plain.stdout.split("\n")[2][:8]
    assert budget_tokens(numbered.stdout) > budget_tokens(plain.stdout)
