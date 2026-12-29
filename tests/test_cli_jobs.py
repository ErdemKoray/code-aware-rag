"""The commands around index jobs (S24): `rag index` holds its repository, `--queue` leaves the
run to the worker, `rag jobs` tells and cancels, and an incomplete index is said."""

import pytest
from service_helpers import DIM, MODEL, service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import Settings
from coderag.embed.base import EmbeddingError
from coderag.embed.fake import FakeEmbedder
from coderag.generate.fake import FakeGenerator
from coderag.service.queue import Queue

runner = CliRunner()
QUESTION = "list the items read_items"


@pytest.fixture
def setup(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv("DEFAULT_REPO", "repo")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM, model=MODEL))
    monkeypatch.setattr(cli, "make_generator", lambda settings, model: FakeGenerator(model))
    return tmp_path


def queue() -> Queue:
    return Queue.from_settings(Settings(_env_file=None))


def invoke(*arguments: str):
    return runner.invoke(app, list(arguments))


def test_index_is_a_job_that_holds_the_repository(setup):
    assert invoke("index").exit_code == 0

    [job] = queue().listed()

    assert (job.repo, job.runner, job.state) == ("repo", "cli", "succeeded")
    assert job.done == job.total > 0


def test_index_is_refused_while_a_job_of_the_repository_waits(setup):
    assert invoke("index").exit_code == 0
    waiting = queue().submit("repo", {}, "worker")

    refused = invoke("index")
    removal = invoke("repo", "remove", "repo", "--yes")

    assert refused.exit_code == 2 and "rag jobs list" in refused.stderr
    assert removal.exit_code == 2 and "cancel it first" in removal.stderr
    assert invoke("jobs", "cancel", waiting.id).exit_code == 0
    assert invoke("index").exit_code == 0
    assert invoke("repo", "remove", "repo", "--yes").exit_code == 0
    assert queue().listed("repo") == []  # its jobs go with it


class Breaking(FakeEmbedder):
    def embed_documents(self, texts):
        raise EmbeddingError("Voyage API error 503; gave up after 7 tries", transient=True)


def test_a_run_that_stops_halfway_is_said_until_a_run_succeeds(setup, monkeypatch):
    assert invoke("index").exit_code == 0
    assert "Warning" not in invoke("search", QUESTION).stderr
    (setup / "repo" / "app" / "helpers.py").write_bytes(b"def whisper(text):\n    return text\n")
    monkeypatch.setattr(cli, "make_embedder", lambda settings: Breaking(dim=DIM, model=MODEL))

    failed = invoke("index")

    assert failed.exit_code == 1
    assert queue().latest("repo").state == "failed"
    monkeypatch.setattr(cli, "make_embedder", lambda settings: FakeEmbedder(dim=DIM, model=MODEL))
    for command in (
        ["search", QUESTION],
        ["search", QUESTION, "--sparse-only"],
        ["context", QUESTION],
        ["ask", QUESTION],
    ):
        result = invoke(*command)
        assert result.exit_code == 0, result.output
        assert "the index of 'repo' is incomplete" in result.stderr, command
        assert "Warning" not in result.stdout

    assert invoke("index").exit_code == 0
    assert "Warning" not in invoke("search", QUESTION).stderr


def test_a_queued_run_waits_for_the_worker_and_can_be_followed_and_cancelled(setup, monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://qdrant.invalid:6333")  # nothing is sent to it

    queued = invoke("index", "--queue", "--max-tokens", "500")

    assert queued.exit_code == 0, queued.output
    job = queue().latest("repo")
    assert (job.state, job.runner, job.options["max_tokens"]) == ("queued", "worker", 500)
    assert job.id in queued.stdout
    assert invoke("index", "--queue").exit_code == 2  # one at a time
    listed = invoke("jobs", "list")
    assert f"{job.id}  repo  queued  0/0  attempts 0" in listed.stdout
    assert "run by:   worker" in invoke("jobs", "show", job.id).stdout
    cancelled = invoke("jobs", "cancel", job.id)
    assert "cancelled" in cancelled.stdout
    assert invoke("jobs", "show", "nothing").exit_code == 2


def test_queueing_needs_a_server_and_is_not_a_dry_run(setup, monkeypatch):
    local = invoke("index", "--queue")
    monkeypatch.setenv("QDRANT_URL", "http://qdrant.invalid:6333")
    dry = invoke("index", "--queue", "--dry-run")

    assert local.exit_code == 2 and "no worker" in local.stderr
    assert dry.exit_code == 2 and "--dry-run" in dry.stderr


def test_a_job_a_command_runs_is_not_cancelled_from_outside(setup):
    with queue().held("repo", {}) as job:
        result = invoke("jobs", "cancel", job.id)

    assert result.exit_code == 2 and "Ctrl+C" in result.stderr
