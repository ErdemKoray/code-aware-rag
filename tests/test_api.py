import json

import pytest
from fastapi.testclient import TestClient
from ledger_helpers import spend_rows
from service_helpers import index_it, make_engine, service_env

from coderag.api.app import create_app
from coderag.config import MissingSettingError
from coderag.generate.base import Usage
from coderag.generate.fake import FakeGenerator
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord


@pytest.fixture
def settings(monkeypatch, tmp_path):
    return service_env(monkeypatch, tmp_path)


@pytest.fixture
def engine(settings):
    opened = make_engine(settings)
    yield opened
    opened.close()


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine))


@pytest.fixture
def indexed(engine, client):
    index_it(engine)
    return client


def parse_events(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.split("\n")
        assert lines[0].startswith("event: ") and lines[1].startswith("data: "), block
        assert len(lines) == 2  # one line of JSON per event
        events.append((lines[0][len("event: ") :], json.loads(lines[1][len("data: ") :])))
    return events


def ask(client, **body):
    return client.post("/query", json={"question": "where is read_items?", **body})


# --- /query -----------------------------------------------------------------------------------


def test_a_query_streams_start_then_deltas_then_sources_then_done(indexed):
    with indexed.stream("POST", "/query", json={"question": "where is read_items?"}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        body = "".join(response.iter_text())

    events = parse_events(body)
    names = [name for name, _ in events]
    assert names[:2] == ["start", "trace"] and names[-2:] == ["sources", "done"]
    assert set(names[2:-2]) == {"delta"} and len(names) > 5  # it came in pieces
    start, sources, done = events[0][1], events[-2][1], events[-1][1]
    assert start["blocks"] >= 1 and start["files"] >= 1 and start["question"]
    trace = events[1][1]
    assert [(b["path"], b["start_line"], b["end_line"]) for b in trace["blocks"]] == [
        (b["path"], b["start_line"], b["end_line"]) for b in sources["blocks"]
    ]
    assert trace["tokens"] == start["context_tokens"] <= trace["budget"]
    text = "".join(data["text"] for name, data in events if name == "delta")
    assert text.startswith("The code is in") and "STATUS" not in text
    assert sources["invalid_citations"] == 0 and sources["uncited"] is False
    assert sources["citations"] and all(item["valid"] for item in sources["citations"])
    block = sources["blocks"][0]
    assert set(block) == {
        "path", "start_line", "end_line", "names", "reasons", "score", "cited",
    }  # fmt: skip
    assert any(item["cited"] for item in sources["blocks"])
    assert done["status"] == "ANSWERED" and done["from_cache"] is False
    assert done["stop_reason"] == "end_turn" and done["usage"]["output_tokens"] > 0
    assert set(done) >= {"model", "cost_usd", "paid_usd", "seconds"}
    assert set(done) >= {"spent_today_usd", "daily_limit_usd", "spent_month_usd"}


def test_a_bad_citation_is_reported_in_the_sources(engine, settings):
    index_it(engine)
    engine._generator_factory = lambda _s, _m: FakeGenerator(bad_citation=True)
    client = TestClient(create_app(engine))

    events = parse_events(ask(client).text)

    sources = dict(events)["sources"]
    assert sources["invalid_citations"] == 1
    bad = [item for item in sources["citations"] if not item["valid"]]
    assert bad[0]["path"] == "no/such_file.py" and bad[0]["reason"]


def test_a_repeated_question_is_answered_from_the_cache(indexed):
    first = dict(parse_events(ask(indexed).text))
    second = dict(parse_events(ask(indexed).text))
    fresh = dict(parse_events(ask(indexed, use_cache=False).text))

    assert first["done"]["from_cache"] is False and second["done"]["from_cache"] is True
    assert second["done"]["paid_usd"] == 0 and fresh["done"]["from_cache"] is False


def test_nothing_found_is_404_before_any_stream(indexed, monkeypatch):
    monkeypatch.setattr("coderag.service.engine.retrieve_context", lambda *args, **kwargs: None)

    response = ask(indexed)

    assert response.status_code == 404 and response.json()["code"] == "no_results"


def test_a_query_before_the_first_index_is_409(client):
    response = ask(client)

    assert response.status_code == 409 and response.json()["code"] == "no_index"


def test_a_missing_key_is_503_not_configured(engine):
    def no_key(_settings, _model):
        raise MissingSettingError("ANTHROPIC_API_KEY is not set")

    index_it(engine)
    engine._generator_factory = no_key

    response = ask(TestClient(create_app(engine)))

    assert response.status_code == 503 and response.json()["code"] == "not_configured"
    assert "sk-" not in response.text


def test_the_spend_limit_holds_for_the_api_and_the_answer_log_is_shared(settings):
    limited = settings.model_copy(update={"answer_daily_limit_usd": 0.01})
    engine = make_engine(limited, FakeGenerator(model="claude-haiku-5-5"))
    try:
        index_it(engine)
        client = TestClient(create_app(engine))
        ledger = Ledger.from_settings(limited)

        assert ask(client, use_cache=False).status_code == 200
        assert ledger.paid_usd("use") > 0  # an API answer is in the ledger the CLI reads
        ledger.log().append(
            LogRecord("claude-haiku-5-5", "v", "ANSWERED", False, Usage(), 0.05, 0.05, 0, 0, 0)
        )
        refused = ask(client, use_cache=False)

        assert refused.status_code == 429 and refused.json()["code"] == "spend_limit"
        assert "ANSWER_DAILY_LIMIT_USD" in refused.json()["detail"]
        assert len(spend_rows(limited)) == 2  # nothing was sent, nothing was paid
    finally:
        engine.close()


def test_a_blank_or_unknown_field_is_422(indexed):
    assert indexed.post("/query", json={"question": "   "}).status_code == 422
    assert indexed.post("/query", json={"question": "x", "modle": "y"}).status_code == 422
    assert indexed.post("/query", json={"question": "x", "tier": "huge"}).status_code == 422
    assert indexed.post("/query", json={"question": "x", "budget": 5}).status_code == 422


# --- /search, /context, /symbols --------------------------------------------------------------


def test_search_returns_ranked_hits_in_every_mode(indexed):
    for mode in ("hybrid", "dense", "sparse"):
        response = indexed.post("/search", json={"query": "read_items", "limit": 5, "mode": mode})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["mode"] == mode and 1 <= len(body["hits"]) <= 5
        assert [hit["rank"] for hit in body["hits"]] == list(range(1, len(body["hits"]) + 1))
        assert "read_items" in {hit["name"] for hit in body["hits"]}
        assert all(hit["text"] is None for hit in body["hits"])


def test_search_can_give_the_text_and_leave_tests_out(indexed):
    response = indexed.post(
        "/search", json={"query": "read_items", "include_text": True, "include_tests": False}
    )

    hits = response.json()["hits"]
    assert hits and all(hit["text"] for hit in hits) and not any(hit["is_test"] for hit in hits)


def test_context_is_the_pack_the_cli_prints(indexed):
    response = indexed.post("/context", json={"query": "read_items", "budget": 3000})

    body = response.json()
    assert response.status_code == 200 and body["tokens"] <= body["budget"] == 3000
    assert "### app/main.py:L" in body["text"] and body["blocks"] and "app/main.py" in body["files"]
    plain = indexed.post(
        "/context", json={"query": "read_items", "budget": 3000, "numbered": False}
    ).json()
    assert "### app/main.py:L" not in plain["text"] and "### app/main.py:" in plain["text"]


def test_context_takes_the_fill_of_the_request(indexed):
    ask = {"query": "read_items", "seeds": 1, "expand": False}

    filled = indexed.post("/context", json=ask).json()
    alone = indexed.post("/context", json={**ask, "fill": 0}).json()

    assert "search result 2" in filled["text"] and "search result 2" not in alone["text"]
    assert indexed.post("/context", json={**ask, "fill": 51}).status_code == 422


def test_symbols_gives_the_data_and_the_text_of_rag_symbol(indexed):
    response = indexed.get("/symbols/read_items")

    body = response.json()
    assert response.status_code == 200 and body["name"] == "read_items"
    (match,) = body["matches"]
    assert match["symbol"]["path"] == "app/main.py" and match["symbol"]["kind"] == "function"
    assert match["symbol"]["signature"].startswith("def read_items")
    assert body["text"].startswith("1 match for 'read_items'")


def test_symbols_takes_a_path_and_reports_what_is_missing(indexed):
    assert indexed.get("/symbols/app/main.py::read_items").status_code == 200
    missing = indexed.get("/symbols/nothing_like_this")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"


def test_the_reads_say_when_there_is_no_index_or_graph(client):
    assert client.post("/search", json={"query": "x"}).json()["code"] == "no_index"
    assert client.post("/context", json={"query": "x"}).json()["code"] == "no_index"
    assert client.get("/symbols/x").json()["code"] == "no_graph"


# --- /index, /health --------------------------------------------------------------------------


def test_an_index_job_is_started_and_asked_about(engine, client):
    started = client.post("/index", json={})

    assert started.status_code == 202
    job = started.json()
    assert job["state"] in {"running", "succeeded"} and job["options"]["dry_run"] is False
    engine.jobs.wait(job["id"], timeout=60)
    done = client.get(f"/index/{job['id']}").json()
    assert done["state"] == "succeeded" and done["error"] is None
    assert done["result"]["embedded"] == done["result"]["chunks"] == done["done"] == done["total"]
    assert client.get("/index").json()["id"] == job["id"]
    assert client.get("/health").json()["points"] == done["result"]["chunks"]


def test_a_dry_run_job_plans_only(engine, client, settings):
    job = client.post("/index", json={"dry_run": True}).json()

    done = engine.jobs.wait(job["id"], timeout=60)

    assert done is not None and done.result is not None and done.result["to_add"] > 0
    assert not settings.graph_db_path.exists()


def test_a_job_that_is_too_big_fails_and_says_why(engine, client):
    engine.settings = engine.settings.model_copy(update={"api_index_max_tokens": 1})
    job = client.post("/index", json={}).json()

    engine.jobs.wait(job["id"], timeout=60)

    failed = client.get(f"/index/{job['id']}").json()
    assert failed["state"] == "failed" and failed["error"]["code"] == "index_refused"


def test_unknown_jobs_are_404(client):
    assert client.get("/index").status_code == 404
    assert client.get("/index/nope").json()["code"] == "not_found"


def test_the_reads_are_503_with_a_retry_hint_while_a_job_writes(indexed, engine):
    engine._indexing = True

    response = indexed.post("/search", json={"query": "read_items"})
    health = indexed.get("/health").json()

    assert response.status_code == 503 and response.json()["code"] == "indexing"
    assert response.headers["retry-after"] == "10"
    assert health["status"] == "indexing" and health["points"] is None
    engine._indexing = False


def test_health_says_what_there_is_and_never_a_key(engine, client, monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-secret-value")
    engine.settings = engine.settings.model_copy(update={"voyage_api_key": "voyage-secret-value"})

    body = client.get("/health").json()

    assert body["status"] == "ok" and body["index_exists"] is False and body["points"] == 0
    assert body["voyage_configured"] is True and body["anthropic_configured"] is False
    assert "voyage-secret-value" not in json.dumps(body)
    assert (body["daily_limit_usd"], body["monthly_limit_usd"]) == (0.5, 5.0)
    assert body["spent_today_usd"] == 0.0 and body["spent_month_usd"] == 0.0


# --- the app ----------------------------------------------------------------------------------


def test_the_docs_and_the_schema_are_served(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) >= {
        "/query", "/search", "/context", "/symbols/{name}", "/index", "/index/{job_id}", "/health",
    }  # fmt: skip
    assert "text/event-stream" in paths["/query"]["post"]["responses"]["200"]["content"]


def test_cors_is_off_by_default_and_follows_the_settings(settings, engine):
    plain = TestClient(create_app(engine))
    headers = {"Origin": "http://site.test", "Access-Control-Request-Method": "POST"}
    assert "access-control-allow-origin" not in plain.options("/search", headers=headers).headers
    assert (
        "access-control-allow-origin"
        not in plain.get("/health", headers={"Origin": "http://site.test"}).headers
    )

    allowed = settings.model_copy(update={"api_cors_origins": ["http://site.test"]})
    other = make_engine(allowed.model_copy(update={"qdrant_path": allowed.qdrant_path / "x"}))
    try:
        client = TestClient(create_app(other))
        answer = client.options("/search", headers=headers)
        assert answer.headers["access-control-allow-origin"] == "http://site.test"
        refused = client.options("/search", headers={**headers, "Origin": "http://evil.test"})
        assert "access-control-allow-origin" not in refused.headers
    finally:
        other.close()
