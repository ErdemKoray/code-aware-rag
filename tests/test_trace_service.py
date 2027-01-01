"""A trace through the service and the HTTP API (S31): the stream, cancelling, what is recorded, and
projects with an adapter for everything, for a part of it and for nothing."""

import json
import shutil
import threading
import time

import pytest
from fastapi.testclient import TestClient
from ledger_helpers import spend_rows
from service_helpers import index_it, make_engine, service_env
from sqlalchemy import select
from test_api import parse_events
from test_context_chain import SHOP
from tracer_helpers import write

from coderag.api.app import create_app
from coderag.config import MissingSettingError
from coderag.db import engine_for
from coderag.db.tables import events
from coderag.generate.base import GenerationError
from coderag.service.errors import ServiceError
from coderag.service.stream import Failed
from coderag.service.tracing import TraceFinished, TraceStarted
from coderag.tracer.chain import TraceLink
from coderag.tracer.fake import ScriptedTurns
from coderag.tracer.loop import Step

HAIKU = "claude-haiku-5-5"
ASKED = "How is a shoe deleted?"
WEB = {path: text for path, text in SHOP.items() if path.startswith("web/") and "test" not in path}
EXPRESS = {
    "server/index.js": """const express = require("express");
const { removeShoe } = require("./shoes");
const app = express();

app.delete("/api/shoes/:id", (req, res) => {
  removeShoe(req.params.id);
  res.sendStatus(204);
});
""",
    "server/shoes.js": """function removeShoe(id) {
  return db.query("DELETE FROM shoes WHERE id = $1", [id]);
}
module.exports = { removeShoe };
""",
}
RUBY = {
    "app/shoes.rb": "class Shoes\n  def destroy(id)\n    DB.run('DELETE FROM shoes')\n  end\nend\n",
    "views/shoes.html": "<form action='/shoes/delete' method='post'>Delete</form>\n",
    "db/schema.sql": "CREATE TABLE shoes (id INT);\n",
}


def step(path, start, end, layer, previous=None):
    given = {"path": path, "start": start, "end": end, "layer": layer, "explanation": "A step."}
    return ("add_link", given | {"previous": previous or 0})


def read(path):
    return ("read", {"path": path, "start": 1, "end": 60})


def finish(**more):
    """What the program still shows as open is no step."""
    return ("finish", {"summary": "The shoe is deleted.", "no_step": list(range(1, 9))} | more)


@pytest.fixture
def project(monkeypatch, tmp_path):
    """An engine over a repository of its own, read as a whole."""
    opened = []

    def make(files, turns):
        monkeypatch.setenv("REPO_SCOPE", "all")
        settings = service_env(monkeypatch, tmp_path)
        shutil.rmtree(settings.repo_path)
        write(settings.repo_path, files)
        engine = make_engine(settings, turns=turns)
        opened.append(engine)
        index_it(engine, repo="repo")
        return engine

    yield make
    for engine in opened:
        engine.close()


def finished(stream) -> TraceFinished:
    last = list(stream)[-1]
    assert isinstance(last, TraceFinished), last
    return last


# --- projects -------------------------------------------------------------------------------------


def test_a_project_whose_every_layer_is_read(project):
    line = SHOP["server/main.py"].split("\n").index("def delete_shoe(shoe_id: int):") + 1
    turns = ScriptedTurns(
        [("links", {"name": "deleteShoe", "direction": "out"}), read("web/src/api.ts")],
        [read("server/main.py"), read("server/shoes.py")],
        [
            step("web/src/api.ts", 5, 7, "request"),
            step("server/main.py", line, line + 2, "endpoint", 1),
            step("server/shoes.py", 13, 14, "service", 2),
        ],
        [finish()],
    )
    made = finished(project(SHOP, turns).trace(ASKED, repo="repo")).trace

    assert made.status == "complete"
    assert [link.certainty for link in made.links] == [None, "certain", "certain"]
    shown = turns.requests[1].messages[-1]["content"][0]["content"]
    assert "certain: sends a request to" in shown and "server/main.py::delete_shoe" in shown


def test_a_project_without_an_adapter_for_its_server(project):
    """The graph knows the request and that nothing is known to answer it; the model finds the route
    by its text, and the connection says that it was read."""
    turns = ScriptedTurns(
        [("links", {"name": "deleteShoe", "direction": "out"}), read("web/src/api.ts")],
        [("search", {"query": "/api/shoes", "exact": True}), read("server/index.js")],
        [step("web/src/api.ts", 5, 7, "request"), step("server/index.js", 5, 8, "endpoint", 1)],
        [finish()],
    )
    made = finished(project(WEB | EXPRESS, turns).trace(ASKED, repo="repo")).trace

    first, second = (turns.requests[n].messages[-1]["content"][0]["content"] for n in (1, 2))
    assert "no endpoint: no_endpoints" in first
    assert "server/index.js:L5| app.delete(" in second
    assert made.status == "complete" and made.links[1].certainty == "read"


def test_a_project_that_no_adapter_reads(project):
    missing = {"layer": "request", "what": "no script sends it", "looked_in": [2]}
    turns = ScriptedTurns(
        [
            ("search", {"query": "shoes", "exact": True}),
            ("search", {"query": "fetch", "exact": True}),
        ],
        [("links", {"name": "destroy", "direction": "in"}), read("app/shoes.rb")],
        [step("views/shoes.html", 1, 1, "screen"), step("app/shoes.rb", 2, 4, "service", 1)],
        [step("db/schema.sql", 1, 1, "data", 2), finish(missing=[missing])],
    )
    done = finished(project(RUBY, turns).trace(ASKED, repo="repo"))

    assert [link.layer for link in done.trace.links] == ["screen", "service", "data"]
    assert {link.certainty for link in done.trace.links[1:]} == {"read"}
    assert done.trace.status == "partial"
    assert (
        "- request: no script sends it\n  looked for with: search for the text 'fetch'" in done.text
    )


# --- the service ----------------------------------------------------------------------------------


@pytest.fixture
def small(monkeypatch, tmp_path):
    """The three files of the service tests, with a script."""
    settings = service_env(monkeypatch, tmp_path)
    opened = []

    def make(*script, turns=None, indexed=True, **update):
        chosen = settings.model_copy(update=update)
        engine = make_engine(chosen, turns=turns or ScriptedTurns(*script, model=HAIKU))
        opened.append(engine)
        if indexed:
            index_it(engine)
        return engine

    yield make
    for engine in opened:
        engine.close()


LOOK = read("app/helpers.py")
FOUND = step("app/helpers.py", 1, 2, "service")


def test_what_a_trace_costs_is_reserved_paid_and_recorded_without_its_content(small):
    engine = small([LOOK], [FOUND], [finish()])
    done = finished(engine.trace("where is the secret recipe?"))

    rows = [row for row in spend_rows(engine.settings) if row["state"] == "paid"]
    assert sum(row["amount_usd"] for row in rows) == pytest.approx(done.trace.cost_usd)
    assert len(rows) == 3 and done.spent_today_usd == pytest.approx(done.trace.cost_usd)
    with engine_for(engine.settings).connect() as connection:
        (row,) = connection.execute(select(events).where(events.c.kind == "trace")).mappings()
    assert (row["steps"], row["tool_calls"], row["results"]) == (3, 3, 1)
    assert (row["status"], row["not_found"], row["source"]) == ("complete", False, "api")
    assert row["paid_usd"] == pytest.approx(done.trace.cost_usd)
    kept = " ".join(str(value) for value in row.values())
    assert "recipe" not in kept and "helpers" not in kept


def test_the_spend_limit_of_the_day_holds_for_a_trace(small):
    engine = small([LOOK], answer_daily_limit_usd=0.0)
    last = list(engine.trace("where?"))[-1]

    assert isinstance(last, Failed) and last.error.code == "spend_limit"
    assert spend_rows(engine.settings) == []


def test_a_question_without_an_index_or_a_key_fails_before_the_stream(small):
    engine = small([LOOK], indexed=False)
    failure = engine.trace("where?").prime()
    assert failure is not None and failure.error.code == "no_index"

    def no_key(settings, model):
        raise MissingSettingError("ANTHROPIC_API_KEY is not set")

    engine._turns_factory = no_key
    with pytest.raises(ServiceError) as raised:
        engine.trace("where?")
    assert raised.value.code == "not_configured"


def test_an_index_can_be_written_while_a_trace_runs(small):
    """The trace holds a copy of the graph, so the file can be replaced."""
    at_work, go_on = threading.Event(), threading.Event()

    def wait(request):
        at_work.set()
        go_on.wait(20)
        return [("links", {"name": "read_items", "direction": "out"})]

    engine = small(wait, [finish()])
    stream = engine.trace("where?")
    assert at_work.wait(20)
    (engine.settings.repo_path / "app/new.py").write_text("def new():\n    pass\n", "utf-8")
    index_it(engine)
    go_on.set()

    assert finished(stream).trace.ending == "finished"


def test_a_request_can_only_make_the_limits_narrower(small):
    engine = small([LOOK], indexed=False)

    assert engine.trace_limits(3, 0.001).steps == 3
    for options in ((11, None), (None, 1.0)):
        with pytest.raises(ServiceError) as raised:
            engine.trace_limits(*options)
        assert raised.value.code == "not_allowed"


# --- the HTTP API ---------------------------------------------------------------------------------


def client_of(engine) -> TestClient:
    return TestClient(create_app(engine))


def test_a_trace_streams_its_links_as_they_are_found(small):
    client = client_of(small([LOOK], [FOUND], [finish()]))
    answer = client.post("/repos/repo/traces", json={"question": "where?"})
    told = parse_events(answer.text)
    by_name = dict(told)

    assert answer.headers["content-type"].startswith("text/event-stream")
    assert [name for name, _ in told] == ["start", "step", "link", "step", "step", "result", "done"]
    assert by_name["start"]["limits"]["steps"] == 10 and by_name["start"]["id"]
    assert by_name["link"] == by_name["result"]["links"][0]
    assert by_name["link"] == {
        "id": 1,
        "layer": "service",
        "path": "app/helpers.py",
        "start_line": 1,
        "end_line": 2,
        "explanation": "A step.",
        "previous": None,
        "relation": "",
        "certainty": None,
        "edge": None,
        "rules": "",
    }
    assert by_name["result"]["status"] == "complete"
    assert "[app/helpers.py:L1-2]" in by_name["result"]["text"]
    assert by_name["done"]["steps"] == 3 and by_name["done"]["cost_usd"] > 0


def test_a_trace_is_cancelled_by_its_id_and_ends_with_what_it_has(small):
    at_work, go_on = threading.Event(), threading.Event()

    def wait(request):
        at_work.set()
        go_on.wait(20)
        return [LOOK]

    engine = small([LOOK], [FOUND], wait)
    client = client_of(engine)
    stream = engine.trace("where?", repo="repo")
    assert at_work.wait(20)
    assert client.post(f"/repos/repo/traces/{stream.id}/cancel").json() == {
        "id": stream.id,
        "cancel_requested": True,
    }
    go_on.set()
    made = finished(stream).trace

    assert (made.ending, made.status, len(made.links)) == ("cancelled", "partial", 1)
    assert client.post(f"/repos/repo/traces/{stream.id}/cancel").status_code == 404  # it is over
    assert client.post("/repos/repo/traces/nobody/cancel").status_code == 404


def test_a_reader_that_goes_away_stops_the_trace(small):
    """What the generator of the response does when the connection is closed."""
    import asyncio

    from coderag.api.sse import trace_events

    engine = small([LOOK], turns=ScriptedTurns([LOOK], wait=0.05))
    stream = engine.trace("where?")

    async def leave():
        pieces = trace_events(stream)
        await anext(pieces)
        await pieces.aclose()

    asyncio.run(leave())

    assert stream.cancelled
    deadline = time.monotonic() + 20
    while engine._traces and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not engine._traces


def test_errors_of_the_api(small):
    client = client_of(small([LOOK], GenerationError("x")))

    assert client.post("/repos/nobody/traces", json={"question": "x"}).status_code == 404
    assert client.post("/repos/repo/traces", json={"question": ""}).status_code == 422
    assert (
        client.post("/repos/repo/traces", json={"question": "x", "tier": "final"}).status_code
        == 422
    )
    assert (
        client.post("/repos/repo/traces", json={"question": "x", "max_steps": 99}).status_code
        == 403
    )
    told = parse_events(client.post("/repos/repo/traces", json={"question": "x"}).text)
    assert dict(told)["result"]["ending"] == "model"  # it failed after the first reply


def test_a_model_that_cannot_be_reached_is_an_error_event(small):
    client = client_of(small(GenerationError("away")))
    told = parse_events(client.post("/repos/repo/traces", json={"question": "x"}).text)

    assert told[-1] == ("error", {"code": "generation_failed", "detail": "away"})


def test_every_event_is_one_line_of_json(small):
    client = client_of(small([LOOK], [FOUND], [("finish", {"summary": "a\n\nb"})]))

    for line in client.post("/repos/repo/traces", json={"question": "x\n\ny"}).text.split("\n"):
        if line.startswith("data: "):
            json.loads(line[len("data: ") :])


def test_a_link_that_is_corrected_or_taken_back_is_told_again(small):
    second = step("app/helpers.py", 1, 1, "service", 1)
    change = ("change_link", {"number": 2, "rules": "It may fail."})
    back = ("withdraw_link", {"number": 1})
    client = client_of(small([LOOK], [FOUND, second], [change, back], [finish()]))
    told = parse_events(client.post("/repos/repo/traces", json={"question": "where?"}).text)
    links = [(name, data) for name, data in told if name in ("link", "withdrawn")]

    assert [(name, data["id"]) for name, data in links] == [
        ("link", 1),
        ("link", 2),
        ("link", 2),
        ("withdrawn", 1),
        ("link", 2),
    ]
    assert links[2][1]["rules"] == "It may fail." and links[4][1]["previous"] is None
    assert dict(told)["result"]["links"] == [links[4][1]] and dict(told)["result"]["open"] == []


def test_the_kinds_of_events(small):
    kinds = [type(event) for event in small([LOOK], [FOUND], [finish()]).trace("where?")]

    assert kinds == [TraceStarted, Step, TraceLink, Step, Step, TraceFinished]
