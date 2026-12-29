import pytest
from qdrant_client import QdrantClient
from service_helpers import service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator

runner = CliRunner()


@pytest.fixture
def served(monkeypatch, tmp_path):
    """`rag serve` with uvicorn replaced by a recorder."""
    service_env(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=8))
    monkeypatch.setattr(cli, "make_generator", lambda settings, model: FakeGenerator())
    monkeypatch.setattr(cli, "configure_logs", lambda *given: None)  # the process's own logging
    calls: list[dict] = []

    def run(application, **options):
        assert options.pop("log_config") is None  # the server's loggers are the program's
        calls.append(options)

    monkeypatch.setattr(cli.uvicorn, "run", run)
    return calls


def test_it_listens_on_localhost_and_the_configured_port_by_default(served):
    result = runner.invoke(app, ["serve"])

    assert result.exit_code == 0, result.output
    assert served == [{"host": "127.0.0.1", "port": 8000}]


def test_the_options_and_the_settings_choose_the_address(served, monkeypatch):
    monkeypatch.setenv("API_PORT", "9100")
    assert runner.invoke(app, ["serve"]).exit_code == 0
    assert runner.invoke(app, ["serve", "--host", "localhost", "--port", "9200"]).exit_code == 0
    assert runner.invoke(app, ["serve", "--host", "::1"]).exit_code == 0

    assert [call["port"] for call in served] == [9100, 9200, 9100]


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "example.com"])
def test_another_address_needs_the_flag(served, host):
    refused = runner.invoke(app, ["serve", "--host", host])

    assert refused.exit_code == 2 and "--allow-remote" in refused.output and not served

    allowed = runner.invoke(app, ["serve", "--host", host, "--allow-remote"])

    assert allowed.exit_code == 0 and served == [{"host": host, "port": 8000}]
    assert "no authentication" in allowed.output


def test_the_address_from_the_settings_is_held_to_the_same_rule(served, monkeypatch):
    monkeypatch.setenv("API_HOST", "0.0.0.0")

    assert runner.invoke(app, ["serve"]).exit_code == 2 and not served


def test_an_index_in_use_by_another_process_is_said_plainly(served, tmp_path):
    other = QdrantClient(path=str(tmp_path / "qdrant"))
    try:
        result = runner.invoke(app, ["serve"])
    finally:
        other.close()

    assert result.exit_code == 2 and "in use by another process" in result.output
    assert not served


def test_the_service_keeps_the_index_while_it_runs(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "configure_logs", lambda *given: None)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=8))
    seen: list[str] = []

    def run(application, **options):
        seen.append(runner.invoke(app, ["index", "--dry-run"]).output)  # a dry run reads the index
        seen.append(runner.invoke(app, ["search", "x"]).output)

    monkeypatch.setattr(cli.uvicorn, "run", run)

    assert runner.invoke(app, ["serve"]).exit_code == 0
    assert "in use by another process" in seen[1]


def test_the_address_it_listens_on_is_a_host_name_it_answers_to(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    monkeypatch.delenv("API_ALLOWED_HOSTS", raising=False)
    monkeypatch.setattr(cli, "configure_logs", lambda *given: None)
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=8))
    hosts: list[list[str]] = []
    monkeypatch.setattr(
        cli.uvicorn,
        "run",
        lambda application, **options: hosts.append(
            application.state.engine.settings.api_allowed_hosts
        ),
    )

    assert runner.invoke(app, ["serve", "--host", "192.168.1.5", "--allow-remote"]).exit_code == 0
    everywhere = runner.invoke(app, ["serve", "--host", "0.0.0.0", "--allow-remote"])

    assert "192.168.1.5" in hosts[0] and "0.0.0.0" not in hosts[1]
    assert everywhere.exit_code == 0 and "API_ALLOWED_HOSTS" in everywhere.output
