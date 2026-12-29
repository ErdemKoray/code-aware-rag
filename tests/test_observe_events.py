"""Every search and answer is an event of counts and codes, never of content (S22)."""

import json

import pytest
from fastapi.testclient import TestClient
from ledger_helpers import event_rows, settings_of
from pydantic import SecretStr
from service_helpers import index_it, make_engine, service_env

from coderag.api.app import create_app
from coderag.cli import app
from coderag.generate.fake import FakeGenerator
from coderag.observe.events import observed
from coderag.service.errors import ServiceError

QUESTION = "where is read_items?"


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return service_env(monkeypatch, tmp_path)


@pytest.fixture
def client(settings):
    engine = make_engine(settings, FakeGenerator(model="claude-haiku-5-5"))
    index_it(engine)
    yield TestClient(create_app(engine))
    engine.close()


def kinds(settings):
    return [(row["kind"], row["source"], row["status"]) for row in event_rows(settings)]


def test_a_search_a_context_and_an_answer_are_each_one_event(client, settings):
    client.post("/repos/repo/search", json={"query": QUESTION})
    client.post("/repos/repo/search", json={"query": QUESTION, "mode": "sparse"})
    client.post("/repos/repo/context", json={"query": QUESTION})
    client.post("/repos/repo/query", json={"question": QUESTION})

    assert kinds(settings) == [
        ("search", "api", "ok"),
        ("search", "api", "ok"),
        ("context", "api", "ok"),
        ("answer", "api", "ANSWERED"),
    ]
    hybrid, sparse, context, answer = event_rows(settings)
    assert (hybrid["mode"], sparse["mode"]) == ("hybrid", "sparse")
    assert hybrid["results"] > 0 and hybrid["not_found"] is False and hybrid["latency_ms"] >= 0
    assert hybrid["embedding_tokens"] > 0 and sparse["embedding_tokens"] == 0
    assert context["context_tokens"] > 0 and context["results"] > 0
    assert answer["model"] == "claude-haiku-5-5" and answer["prompt_version"]
    assert answer["input_tokens"] + answer["cache_write_tokens"] > 0
    assert answer["paid_usd"] > 0 and answer["cost_usd"] >= answer["paid_usd"]
    assert answer["citations"] == 1 and answer["invalid_citations"] == 0
    assert hybrid["repo"] == settings.repo_path.resolve().name
    assert "read_items" not in json.dumps(event_rows(settings), default=str)


def test_an_answer_that_is_refused_is_an_event_with_its_code(settings):
    engine = make_engine(
        settings.model_copy(update={"answer_daily_limit_usd": 0.0}),
        FakeGenerator(model="claude-haiku-5-5"),
    )
    try:
        index_it(engine)
        TestClient(create_app(engine)).post("/repos/repo/query", json={"question": QUESTION})
    finally:
        engine.close()

    assert kinds(settings) == [("answer", "api", "spend_limit")]


def test_a_search_that_fails_is_an_event_with_its_code(settings):
    engine = make_engine(settings, FakeGenerator())  # nothing was indexed
    try:
        client = TestClient(create_app(engine))
        assert client.post("/repos/repo/search", json={"query": QUESTION}).status_code == 409
    finally:
        engine.close()

    assert kinds(settings) == [("search", "api", "no_index")]


def test_the_command_line_records_its_searches(client, settings, monkeypatch):
    from typer.testing import CliRunner

    client.app.state.engine.close()  # local Qdrant: one holder at a time

    result = CliRunner().invoke(app, ["search", "--sparse-only", "read_items"])

    assert result.exit_code == 0, result.output
    assert kinds(settings) == [("search", "cli", "ok")]
    assert event_rows(settings)[0]["mode"] == "sparse"


def test_a_database_that_cannot_be_written_does_not_fail_the_request(tmp_path, caplog):
    settings = settings_of(tmp_path)
    settings.database_url = SecretStr("postgresql://u@127.0.0.1:1/none")

    with observed(settings, "search", source="cli") as event:
        event.results = 1

    assert "an event could not be recorded" in caplog.text


@pytest.mark.parametrize(
    ("raised", "status"),
    [
        (ServiceError("no_results", "nothing"), "no_results"),
        (ValueError("bad"), "ValueError"),
        (KeyboardInterrupt(), "aborted"),
    ],
)
def test_however_the_block_ends_the_event_says_so(tmp_path, raised, status):
    settings = settings_of(tmp_path)

    with pytest.raises(type(raised)):
        with observed(settings, "search", source="api"):
            raise raised

    assert [row["status"] for row in event_rows(settings)] == [status]
