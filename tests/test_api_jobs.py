"""Index jobs over HTTP (S24): live progress, cancelling, the warning of an incomplete index, and,
with a Qdrant server, reads that are refused only for the repository that is being written."""

import json
import threading

import pytest
from fastapi.testclient import TestClient
from job_helpers import FUNCTIONS, Clients, Counting, job_env, make_repo

from coderag.api.app import create_app
from coderag.api.sse import job_events
from coderag.generate.fake import FakeGenerator
from coderag.service.engine import Engine
from coderag.service.worker import Worker

CHUNKS = FUNCTIONS + 1


class Gate(Counting):
    """Holds the second group until the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        self.calls_made = 0
        self.holding, self.go = threading.Event(), threading.Event()

    def embed_documents(self, texts):
        self.calls_made += 1
        if self.calls_made == 2:
            self.holding.set()
            assert self.go.wait(timeout=60)
        return super().embed_documents(texts)


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setenv("API_INDEX_ENABLED", "true")
    monkeypatch.setenv("API_ALLOWED_HOSTS", "testserver")
    monkeypatch.setenv("REPO_PATH", str(tmp_path / "one"))
    monkeypatch.setenv("JOB_RETRY_SECONDS", "0")
    made = job_env(monkeypatch)
    make_repo(made, tmp_path, "one")
    return made


def engine_with(settings, embedder, **options) -> Engine:
    return Engine(settings, lambda _: embedder, lambda _s, _m: FakeGenerator(), **options)


@pytest.fixture
def gate():
    return Gate()


@pytest.fixture
def engine(settings, gate):
    made = engine_with(settings, gate)
    yield made
    gate.go.set()
    made.close()


@pytest.fixture
def client(engine):
    return TestClient(create_app(engine))


def submit(client, repo="one", **body) -> str:
    response = client.post(f"/repos/{repo}/index", json=body)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def events_of(response) -> list[dict]:
    return [
        json.loads(line.removeprefix("data: "))
        for line in response.iter_lines()
        if line.startswith("data: ")
    ]


def test_the_progress_of_a_job_is_streamed_until_it_is_over(engine, client, gate):
    job = submit(client)
    assert gate.holding.wait(timeout=60)
    running = client.get(f"/repos/one/index/{job}").json()
    assert (running["state"], running["phase"]) == ("running", "code")
    assert (running["done"], running["total"]) == (64, CHUNKS)
    assert running["tokens"] > 0 and running["attempts"] == 1 and running["repo"] == "one"

    threading.Timer(0.8, gate.go.set).start()
    with client.stream("GET", f"/repos/one/index/{job}/events") as response:
        seen = events_of(response)

    assert response.headers["content-type"].startswith("text/event-stream")
    assert seen[0]["state"] == "running" and seen[0]["done"] == 64
    assert seen[-1]["state"] == "succeeded" and seen[-1]["done"] == CHUNKS
    assert len(seen) == len({json.dumps(event, sort_keys=True) for event in seen})


def test_the_events_of_an_unknown_job_are_404(client):
    response = client.get("/repos/one/index/nothing/events")

    assert response.status_code == 404 and response.json()["code"] == "not_found"


def test_a_cancelled_job_leaves_a_warning_on_every_read_until_one_succeeds(engine, client, gate):
    job = submit(client)
    assert gate.holding.wait(timeout=60)

    asked = client.post(f"/repos/one/index/{job}/cancel").json()
    assert asked["cancel_requested"] is True
    gate.go.set()
    ended = engine.jobs.wait(job, timeout=60)
    assert ended.state == "cancelled"

    search = client.post("/repos/one/search", json={"query": "one_1"}).json()
    context = client.post("/repos/one/context", json={"query": "one_1"})
    answer = client.post("/repos/one/query", json={"question": "one_1"})
    status = client.get("/repos/one").json()

    assert search["hits"] and "incomplete" in search["warning"]
    # the graph is made at the end of a run, which this one did not reach
    assert context.status_code == 409 or "incomplete" in context.json()["warning"]
    assert answer.status_code in (200, 409)
    assert "incomplete" in status["warning"]

    whole = submit(client)
    assert engine.jobs.wait(whole, timeout=60).state == "succeeded"

    assert client.post("/repos/one/search", json={"query": "one_1"}).json()["warning"] is None
    assert client.post("/repos/one/context", json={"query": "one_1"}).json()["warning"] is None
    assert client.get("/repos/one").json()["warning"] is None


def test_an_answer_from_an_incomplete_index_says_so_at_its_start(engine, client, gate):
    gate.go.set()
    assert engine.jobs.wait(submit(client), timeout=60).state == "succeeded"

    def ask() -> dict:
        response = client.post("/repos/one/query", json={"question": "one_1"})
        assert response.status_code == 200, response.text
        start = response.text.split("\n\n")[0].split("data: ")[1]
        return json.loads(start)

    assert ask()["warning"] is None
    # a run that began and did not finish
    from coderag.repos import Registry

    Registry.from_settings(engine.settings).mark_incomplete("one")
    assert "incomplete" in ask()["warning"]
    assert (
        "incomplete" in client.post("/repos/one/context", json={"query": "one_1"}).json()["warning"]
    )


def test_cancelling_is_off_when_indexing_is(settings, gate):
    engine = engine_with(settings.model_copy(update={"api_index_enabled": False}), gate)
    held = engine.jobs.queue.submit("one", {}, "worker")
    try:
        response = TestClient(create_app(engine)).post(f"/repos/one/index/{held.id}/cancel")
    finally:
        engine.close()

    assert response.status_code == 403 and response.json()["code"] == "not_allowed"


def test_jobs_are_known_and_run_after_a_restart(settings, gate):
    first = engine_with(settings, gate)
    job = first.jobs.queue.submit("one", {}, "api")  # queued, and the service stops
    first.close()

    second = engine_with(settings, Counting())
    second.jobs.resume()
    try:
        assert second.jobs.wait(job.id, timeout=60).state == "succeeded"
        assert second.latest_index_job("one").id == job.id
    finally:
        second.close()


def test_a_service_that_stops_gives_its_running_job_back(settings, gate):
    engine = engine_with(settings, gate)
    job = engine.start_index(repo="one")
    assert gate.holding.wait(timeout=60)

    threading.Timer(0.2, gate.go.set).start()
    engine.close()

    left = engine.jobs.get(job.id)
    assert (left.state, left.attempts) == ("queued", 0)


def test_with_a_server_the_worker_runs_the_jobs_and_only_that_repository_is_refused(
    settings, tmp_path
):
    make_repo(settings, tmp_path, "two", functions=5)
    clients, gate = Clients(), Gate()
    shared = clients(settings)
    clients.made = {"one": shared, "two": shared}  # one server for both
    served = settings.model_copy(update={"qdrant_url": "http://qdrant.invalid:6333"})
    engine = engine_with(served, gate, client=shared)
    client = TestClient(create_app(engine))
    worker = Worker(settings, lambda _: Counting(), client_factory=clients)
    try:
        submit(client, "two")
        assert engine.jobs.runner == "worker"
        assert worker.run_one().state == "succeeded"  # the service did not take it

        submit(client, "one")
        running = threading.Thread(
            target=Worker(settings, lambda _: gate, client_factory=clients).run_one
        )
        running.start()
        assert gate.holding.wait(timeout=60)

        refused = client.post("/repos/one/search", json={"query": "one_1"})
        other = client.post("/repos/two/search", json={"query": "two_1"})
        health = client.get("/health").json()
        status = client.get("/repos/one").json()
        gate.go.set()
        running.join(timeout=60)

        assert refused.status_code == 503 and refused.json()["code"] == "indexing"
        assert other.status_code == 200 and other.json()["warning"] is None
        assert health["indexing"] is True and status["indexing"] is True
        assert client.post("/repos/one/search", json={"query": "one_1"}).status_code == 200
    finally:
        gate.go.set()
        engine.close()


def test_the_event_stream_keeps_a_quiet_connection_alive():
    import asyncio

    from coderag.api import schemas, sse

    waiting = schemas.JobResponse(
        id="j",
        repo="one",
        state="queued",
        options={},
        created=0,
        started=None,
        finished=None,
        phase=None,
        done=0,
        total=0,
        tokens=0,
        attempts=0,
        cancel_requested=False,
        result=None,
        error=None,
    )
    done = waiting.model_copy(update={"state": "succeeded"})
    reads = iter([waiting] * 40 + [done])

    async def collect() -> list[str]:
        return [text async for text in job_events(lambda: next(reads), poll=0.0)]

    old, sse.KEEPALIVE_SECONDS = sse.KEEPALIVE_SECONDS, 0.0
    try:
        sent = asyncio.run(collect())
    finally:
        sse.KEEPALIVE_SECONDS = old

    assert sent[0].startswith("event: job") and ": waiting\n\n" in sent
    assert sum(text.startswith("event: job") for text in sent) == 2
