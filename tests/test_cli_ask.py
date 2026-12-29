import pytest
from index_helpers import APP, HELPERS, TESTS
from ledger_helpers import event_rows
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import MissingSettingError, Settings
from coderag.embed.fake import FakeEmbedder
from coderag.generate.base import GenerationError
from coderag.generate.fake import FakeGenerator

runner = CliRunner()
DIM = 8
MODEL = "fake-embedder"
QUESTION = "list the items read_items"


class Setup:
    def __init__(self, generator: FakeGenerator, tmp_path) -> None:
        self.generator = generator
        self.made: list[str] = []  # the models asked for


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("QDRANT_COLLECTION", "test_chunks")
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "500000")
    monkeypatch.setenv("MAX_CHUNK_BYTES", "4000")
    monkeypatch.setenv("VOYAGE_MODEL", MODEL)
    monkeypatch.setenv("EMBEDDING_DIM", str(DIM))
    monkeypatch.setenv("ANSWER_CACHE_PATH", str(tmp_path / "answers.sqlite"))
    for name in ("ANSWER_MODEL", "ANSWER_FINAL_MODEL", "ANSWER_DAILY_LIMIT_USD"):
        monkeypatch.delenv(name, raising=False)
    fake = FakeEmbedder(dim=DIM, model=MODEL)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: fake)
    state = Setup(FakeGenerator("claude-haiku-5-5"), tmp_path)

    def make(settings, model):
        state.made.append(model)
        return FakeGenerator(model) if model != "claude-haiku-5-5" else state.generator

    monkeypatch.setattr(cli, "make_generator", make)
    repo = tmp_path / "repo"
    for name, source in (
        ("app/main.py", APP),
        ("app/helpers.py", HELPERS),
        ("tests/test_main.py", TESTS),
    ):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(source)
    assert runner.invoke(app, ["index"], env={"REPO_PATH": str(repo)}).exit_code == 0
    return state


def ask(*options: str, question: str = QUESTION):
    return runner.invoke(app, ["ask", question, *options])


def test_the_answer_is_printed_with_its_citation_and_the_report_goes_to_the_error_output(setup):
    result = ask()

    assert result.exit_code == 0, result.output
    assert result.stdout.startswith("The code is in") and "STATUS" not in result.stdout
    assert "claude-haiku-5-5" in result.stderr and "tokens:" in result.stderr
    assert "1 citations, 0 invalid" in result.stderr
    assert "spent on asking (UTC): today $" in result.stderr
    assert "tokens:" not in result.stdout


def test_the_model_is_given_the_numbered_context_of_rag_context(setup):
    ask("--seeds", "1")

    (sent,) = setup.generator.requests
    shown = runner.invoke(app, ["context", QUESTION, "--seeds", "1"])
    assert sent.context == shown.stdout.rstrip("\n") and sent.question == QUESTION


def test_the_same_question_is_answered_from_the_cache_the_second_time(setup):
    first = ask()
    second = ask()

    assert second.exit_code == 0 and len(setup.generator.requests) == 1
    assert second.stdout == first.stdout
    assert "from the answer cache" in second.stderr and "$0 paid" in second.stderr
    assert "tokens of the first call" in second.stderr and "[tokens:" in first.stderr


def test_no_cache_asks_again_and_show_context_prints_what_is_sent(setup):
    ask()

    again = ask("--no-cache", "--show-context")

    assert len(setup.generator.requests) == 2
    assert "### " in again.stderr and "| " in again.stderr


def test_every_answer_is_an_event_with_its_tokens_and_no_text(setup):
    ask()
    ask()

    first, second = event_rows(Settings())
    assert (first["kind"], first["source"], first["mode"]) == ("answer", "cli", "hybrid")
    assert first["status"] == "ANSWERED" and first["not_found"] is False
    assert first["output_tokens"] > 0 and first["paid_usd"] > 0 and first["citations"] == 1
    assert first["embedding_tokens"] > 0 and first["latency_ms"] >= 0 and first["results"] > 0
    assert second["from_cache"] and second["paid_usd"] == 0 and second["output_tokens"] == 0
    assert first["repo"] == second["repo"] and first["repo"]
    assert "read_items" not in str(first) + str(second)  # the question is not kept


def test_the_final_model_and_an_explicit_model_are_chosen_by_their_options(setup):
    ask("--final")
    ask("--model", "claude-sonnet-5-5")

    assert setup.made == ["claude-sonnet-5-6", "claude-sonnet-5-5"]
    assert ask().exit_code == 0 and setup.made[-1] == "claude-haiku-5-5"


def test_invalid_citations_are_listed_and_strict_makes_them_an_exit_code(setup):
    setup.generator = FakeGenerator("claude-haiku-5-5", bad_citation=True)

    lenient = ask("--no-cache")
    strict = ask("--no-cache", "--strict")

    assert lenient.exit_code == 0 and "invalid citation no/such_file.py:L1-2" in lenient.stderr
    assert "2 citations, 1 invalid" in lenient.stderr
    assert strict.exit_code == 3


def test_a_missing_key_is_named_and_a_failed_call_is_reported(setup, monkeypatch):
    def no_key(settings, model):
        raise MissingSettingError("ANTHROPIC_API_KEY is not set; add it to .env")

    monkeypatch.setattr(cli, "make_generator", no_key)
    missing = ask()
    assert missing.exit_code == 2 and "ANTHROPIC_API_KEY is not set" in missing.stderr

    class Failing(FakeGenerator):
        def generate(self, request, on_text=None):
            raise GenerationError("could not reach the Anthropic API")

    monkeypatch.setattr(cli, "make_generator", lambda settings, model: Failing())
    failed = ask()
    assert failed.exit_code == 1 and "could not reach" in failed.stderr


def test_the_spend_limit_stops_a_call_before_it_is_made(setup, monkeypatch):
    first = ask()
    assert first.exit_code == 0
    monkeypatch.setenv("ANSWER_DAILY_LIMIT_USD", "0.0000001")

    result = ask("--no-cache")

    assert result.exit_code == 1 and "past the limit" in result.stderr
    assert len(setup.generator.requests) == 1


def test_the_options_are_checked_and_a_question_without_results_says_so(setup, tmp_path):
    assert ask("--max-tokens", "0").exit_code == 2
    assert ask("--effort", "extreme").exit_code == 2
    assert ask("--budget", "0").exit_code == 2
    assert ask("--seeds", "0").exit_code == 2
    assert ask("--budget", "5").exit_code == 1  # nothing fits: no context, nothing is sent
    assert setup.generator.requests == []


def test_a_missing_graph_is_reported_before_anything_is_sent(setup, tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPH_DB_PATH", str(tmp_path / "nowhere.sqlite"))

    result = ask()

    assert result.exit_code == 2 and "there is no graph" in result.stderr
    assert setup.made == []


def test_an_answer_without_citations_is_reported_and_strict_fails_on_it(setup):
    setup.generator = FakeGenerator("claude-haiku-5-5", reply="STATUS: ANSWERED\nIt just works.")

    result = ask("--strict")

    assert result.exit_code == 3 and "cites nothing" in result.stderr
    assert result.stdout.startswith("It just works.")
