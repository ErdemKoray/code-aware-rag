"""A repository over a limit is refused before anything is sent, and the reason is said (S24)."""

import pytest
from service_helpers import DIM, MODEL, make_engine, service_env
from typer.testing import CliRunner

from coderag import cli
from coderag.cli import app
from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.service.indexing import RepoTooLarge
from coderag.service.repository import read_sources

LIMITS = (
    ("REPO_MAX_FILES", "2", "3 files to index, more than the 2 allowed"),
    ("REPO_MAX_BYTES", "50", "bytes, more than the 50 allowed"),
    ("REPO_MAX_TOKENS", "20", "embedding tokens, more than the 20 allowed"),
)


class Untouchable(FakeEmbedder):
    def embed_documents(self, texts):
        raise AssertionError("a refused repository was sent to the embedder")


def test_the_defaults_take_the_target_repository_with_room():
    settings = Settings(_env_file=None)

    # the pinned FastAPI repository as measured in sprint 24
    assert settings.repo_max_files > 832
    assert settings.repo_max_bytes > 4_630_345
    assert settings.repo_max_tokens > 1_125_839


@pytest.mark.parametrize(("name", "value", "said"), LIMITS)
def test_a_repository_over_a_limit_is_refused_with_the_reason(
    monkeypatch, tmp_path, name, value, said
):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv(name, value)

    with pytest.raises(RepoTooLarge, match=said) as refused:
        read_sources(Settings(_env_file=None))

    assert name in str(refused.value)


def test_a_repository_at_the_limit_is_taken(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv("REPO_MAX_FILES", "3")

    assert read_sources(Settings(_env_file=None)).code


@pytest.mark.parametrize(("name", "value", "said"), LIMITS)
def test_the_command_refuses_before_an_embedder_is_made(monkeypatch, tmp_path, name, value, said):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv(name, value)

    def refuse(settings):
        raise AssertionError("an embedder was made")

    monkeypatch.setattr(cli, "make_embedder", refuse)

    for command in (["index"], ["index", "--dry-run"]):
        result = CliRunner().invoke(app, command)

        assert result.exit_code == 2, result.output
        assert name in result.stderr


@pytest.mark.parametrize(("name", "value", "said"), LIMITS)
def test_a_job_over_a_limit_fails_with_the_reason_and_sends_nothing(
    monkeypatch, tmp_path, name, value, said
):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv(name, value)
    engine = make_engine(Settings(_env_file=None))
    engine._embedder = Untouchable(dim=DIM, model=MODEL)
    try:
        job = engine.start_index()
        ended = engine.jobs.wait(job.id, timeout=60)
    finally:
        engine.close()

    assert ended.state == "failed"
    assert ended.error.code == "repo_too_large" and name in ended.error.detail
