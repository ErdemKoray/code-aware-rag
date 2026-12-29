"""Structured logs: one JSON object a line, counts and codes, no content (S22)."""

import io
import json
import logging
import threading

import pytest
from fastapi.testclient import TestClient
from service_helpers import index_it, make_engine, service_env
from typer.testing import CliRunner

from coderag.api.app import create_app
from coderag.cli import app
from coderag.observe.logs import JsonFormatter, TextFormatter, configure
from coderag.service import worker


@pytest.fixture
def logged():
    """What the configured root logger writes, as parsed JSON lines; the handlers are put back."""
    root = logging.getLogger()
    before = root.handlers, root.level
    access = logging.getLogger("uvicorn.access")
    disabled = access.disabled
    stream = io.StringIO()
    configure("json", "info")
    root.handlers[0].setStream(stream)
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    root.handlers, access.disabled = before[0], disabled
    root.setLevel(before[1])


def test_a_line_has_the_message_and_its_fields(logged):
    logging.getLogger("coderag.test").info("done %d", 3, extra={"fields": {"tokens": 7}})

    (line,) = logged()
    assert (line["message"], line["level"], line["logger"], line["tokens"]) == (
        "done 3",
        "info",
        "coderag.test",
        7,
    )
    assert line["time"].endswith("+00:00")


def test_of_an_exception_only_its_type_and_place_are_written(logged):
    try:
        raise ValueError("the question was: where is my secret?")
    except ValueError:
        logging.getLogger("coderag.test").exception("it failed")

    (line,) = logged()
    assert line["error"] == "ValueError" and "test_observe_logs.py" in line["traceback"][0]
    assert "secret" not in json.dumps(line)


def test_each_request_is_one_line_with_its_route_and_not_its_path(logged, monkeypatch, tmp_path):
    engine = make_engine(service_env(monkeypatch, tmp_path))
    try:
        index_it(engine)
        client = TestClient(create_app(engine))
        client.get("/repos/repo/symbols/read_items")
        client.post("/repos/repo/search", json={"query": "where is read_items?"})
        client.get("/health")
        client.get("/no/such/place")
    finally:
        engine.close()

    lines = logged()
    requests = [(x["route"], x["status"]) for x in lines if x["message"] == "request"]
    assert requests == [
        ("/repos/{repo_id}/symbols/{name:path}", 200),
        ("/repos/{repo_id}/search", 200),
        ("(unmatched)", 404),
    ]
    events = [x for x in lines if x["message"] == "event"]
    assert [x["kind"] for x in events] == ["search"]
    assert "read_items" not in json.dumps(lines)


def test_the_text_format_keeps_the_fields():
    record = logging.LogRecord("coderag", logging.INFO, "x.py", 1, "event", None, None)
    record.fields = {"kind": "search", "results": 2}

    assert TextFormatter().format(record).endswith("event kind=search results=2")
    assert json.loads(JsonFormatter().format(record))["results"] == 2


# --- the worker --------------------------------------------------------------------------------


def test_the_worker_says_what_it_can_reach_and_stops_when_told(monkeypatch, tmp_path, caplog):
    settings = service_env(monkeypatch, tmp_path)
    stop = threading.Event()
    seen: list[worker.Reach] = []

    def check(chosen):
        seen.append(worker.Reach(database=len(seen) > 0, qdrant=None))
        if len(seen) == 3:
            stop.set()
        return seen[-1]

    monkeypatch.setattr(worker, "check", check)
    with caplog.at_level(logging.INFO):
        worker.run(settings, stop, lambda _: None, interval=0.001)  # no server: it only waits

    messages = [r.message for r in caplog.records if r.name == "coderag.service.worker"]
    local, *rest = messages[1:]
    assert messages[0] == "worker started" and local.startswith("no QDRANT_URL")
    assert rest == ["worker waiting", "worker ready", "worker stopped"]


def test_the_worker_check_leaves_a_local_index_alone(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)

    result = CliRunner().invoke(app, ["worker", "--check"])

    assert result.exit_code == 0, result.output
    assert "database: ok" in result.stdout and "local mode, not opened" in result.stdout
    assert not (tmp_path / "qdrant").exists()


def test_the_worker_check_fails_when_a_server_is_missing(monkeypatch, tmp_path):
    service_env(monkeypatch, tmp_path)
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:1")

    result = CliRunner().invoke(app, ["worker", "--check"])

    assert result.exit_code == 1 and "qdrant: unreachable" in result.stdout
