"""Smoke test of the compose stack (S22): the services come up, /health is green and a search
returns results; and the job queue (S24) does its work on PostgreSQL and a Qdrant server.

    uv run python scripts/smoke.py

It needs Docker, no key and no clone, and sends nothing to any paid service: the repository of the
stack is this project's own `src/coderag` (mounted read only), the few chunks it searches are made
from it with the fake embedder, and the search is by words. It runs as a compose project of its own
(`coderag-smoke`), on ports and volumes of its own, so a stack that is running for development is
not touched; that project and its volumes are removed at the end. `smoke.compose.yml` keeps the
keys of `.env` out of it.

For the jobs, folders of `src/coderag` are registered as repositories of their own, the real worker
is stopped and `smoke_worker.py` stands in for it with the fake embedder: three jobs run at the same
time, a repository over a limit is refused, a queued job is cancelled, and a worker is killed in
mid-job and another finishes it without embedding the stored chunks again.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient

from coderag.config import Settings
from coderag.embed.fake import FakeEmbedder
from coderag.embed.text import embedding_text
from coderag.graph.build import read_repository
from coderag.index.pipeline import select_chunks
from coderag.index.sparse import average_length
from coderag.index.store import ChunkStore

ROOT = Path(__file__).resolve().parent.parent
PROJECT = "coderag-smoke"
REPO = "coderag"  # the folder in CODERAG_REPOS, which the service registers under this id
COLLECTION = "smoke_chunks"
API = "http://127.0.0.1:18000"
QDRANT = "http://127.0.0.1:16333"
FILES = ("-f", "docker-compose.yml", "-f", "scripts/smoke.compose.yml")
GROUP = 64  # chunks the pipeline embeds and stores together
ENVIRONMENT = {
    "CODERAG_API_PORT": "18000",
    "CODERAG_QDRANT_PORT": "16333",
    "CODERAG_POSTGRES_PORT": "15432",
    "QDRANT_COLLECTION": COLLECTION,
    "CODERAG_REPOS": str(ROOT / "src"),
    "CODERAG_REPO": REPO,
}


def compose(*arguments: str, capture: bool = False) -> str:
    done = subprocess.run(
        ["docker", "compose", "-p", PROJECT, *FILES, *arguments],
        cwd=ROOT,
        env={**os.environ, **ENVIRONMENT},
        capture_output=capture,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return done.stdout or ""


def call(path: str, body: dict[str, Any] | None = None) -> Any:
    request = urllib.request.Request(
        API + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def seed() -> int:
    """Put the chunks of this package into the server's collection, without any service."""
    files = read_repository(ROOT / "src" / "coderag" / "index", 500_000, 4_000)
    chunks = select_chunks(files)
    texts = [embedding_text(chunk) for chunk in chunks]
    embedder = FakeEmbedder(dim=Settings(_env_file=None).embedding_dim, model="smoke")
    client = QdrantClient(url=QDRANT)
    try:
        store = ChunkStore(client, COLLECTION, embedder.dim, embedder.model)
        store.ensure(average_length=average_length(texts))
        store.upsert(chunks, texts, embedder.embed_documents(texts))
        return store.count()
    finally:
        client.close()


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"ok: {message}", flush=True)


def check() -> None:
    health = call("/health")
    expect(health["status"] == "ok", "/health is green")
    expect(health["database"] and health["qdrant"] == "server", "it uses PostgreSQL and a server")

    listed = call("/repos")["repositories"]
    expect([item["id"] for item in listed] == [REPO], "the repository of the stack is registered")

    points = seed()
    held = call(f"/repos/{REPO}")
    expect(held["index_exists"] and held["points"] == points, f"the index holds {points}")

    found = call(f"/repos/{REPO}/search", {"query": "reciprocal rank fusion", "mode": "sparse"})
    expect(len(found["hits"]) > 0, f"a search returns results ({len(found['hits'])})")

    query = "select kind, source, status, results from events"
    events = compose(
        "exec", "-T", "postgres", "psql", "-U", "coderag", "-d", "coderag", "-tAc", query,
        capture=True,
    )  # fmt: skip
    expect("search|api|ok|" in events, "the search is an event in PostgreSQL")

    logs = compose("logs", "--no-log-prefix", "api", capture=True)
    lines = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    routes = [line.get("route") for line in lines if line.get("message") == "request"]
    expect("/repos/{repo_id}/search" in routes, "the API logs JSON lines")
    expect("reciprocal" not in logs, "the query is in no log line")

    compose("exec", "-T", "worker", "rag", "worker", "--check", capture=True)
    expect(True, "the worker reaches the database and Qdrant")
    compose("exec", "-T", "api", "sh", "-c", "test ! -e /app/.env", capture=True)
    expect(True, "there is no .env in the image")


def events(path: str) -> list[dict[str, Any]]:
    """The events of a stream that ends by itself."""
    with urllib.request.urlopen(API + path, timeout=30) as response:
        text = response.read().decode()
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def stand_in(mode: str, *, detached: bool = False, environment: tuple[str, ...] = ()) -> str:
    """Run smoke_worker.py in a container of the worker's service; its name."""
    name = f"{PROJECT}-stand-in-{mode}"
    arguments = ["run", "--no-deps", "-T", "--name", name]
    arguments += ["-v", f"{ROOT / 'scripts'}:/app/smoke:ro"]
    for pair in ("VOYAGE_MODEL=smoke", *environment):
        arguments += ["-e", pair]
    arguments.append("-d" if detached else "--rm")
    compose(*arguments, "worker", "python", "/app/smoke/smoke_worker.py", mode, capture=detached)
    return name


def submit(repo: str) -> str:
    return call(f"/repos/{repo}/index", {})["id"]


def job_of(repo: str, job: str) -> dict[str, Any]:
    return call(f"/repos/{repo}/index/{job}")


def check_jobs() -> None:
    compose("stop", "worker")  # from here on the stand-in is the only worker
    # Small folders: a job of the API may embed 100,000 tokens. The last one needs more than GROUP
    # chunks, so that its worker can be killed between two groups.
    for name in ("index", "service", "chunking", "embed"):
        compose("exec", "-T", "api", "rag", "repo", "add", name, f"data/repos/{REPO}/{name}",
                capture=True)  # fmt: skip

    three = {name: submit(name) for name in ("index", "service", "chunking")}
    expect(job_of("index", three["index"])["state"] == "queued", "the API leaves jobs to a worker")
    stand_in("meet")
    ended = [job_of(name, job) for name, job in three.items()]
    expect(
        all(job["state"] == "succeeded" for job in ended),
        "three index jobs embedded at the same time and succeeded",
    )
    seen = events(f"/repos/index/index/{three['index']}/events")
    expect(seen[-1]["done"] == seen[-1]["total"] > 0, "the progress of a job is streamed")
    found = call("/repos/service/search", {"query": "job queue", "mode": "sparse"})
    expect(len(found["hits"]) > 0 and found["warning"] is None, "a new repository is searched")

    refused = submit("embed")
    stand_in("drain", environment=("REPO_MAX_FILES=1",))
    job = job_of("embed", refused)
    expect(
        job["state"] == "failed" and job["error"]["code"] == "repo_too_large",
        f"a repository over a limit is refused: {job['error']['detail']}",
    )

    waiting = submit("embed")
    cancelled = call(f"/repos/embed/index/{waiting}/cancel", {})
    expect(cancelled["state"] == "cancelled", "a queued job is cancelled")

    job_id = submit("embed")
    container = stand_in("hang", detached=True)
    deadline = time.monotonic() + 120
    job = job_of("embed", job_id)
    while job["done"] < GROUP and job["state"] != "failed" and time.monotonic() < deadline:
        time.sleep(0.5)
        job = job_of("embed", job_id)
    last = f"{job['state']}, {job['done']} of {job['total']}, {job['error']}"
    subprocess.run(["docker", "kill", container], check=True, capture_output=True)
    subprocess.run(["docker", "rm", container], check=True, capture_output=True)
    job = job_of("embed", job_id)
    expect(
        job["state"] == "running" and job["done"] == GROUP,
        f"a worker is killed in mid-job ({last})",
    )
    time.sleep(6)  # the stand-in's lease
    stand_in("drain")
    job = job_of("embed", job_id)
    result = job["result"]
    expect(
        job["state"] == "succeeded" and job["attempts"] == 2,
        "another worker takes the job and finishes it",
    )
    expect(
        result["already_stored"] == GROUP and result["embedded"] == result["chunks"] - GROUP,
        f"it embeds the {result['embedded']} chunks that were missing, not all {result['chunks']}",
    )


def main() -> int:
    try:
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "300")
        check()
        check_jobs()
    except Exception as error:
        print(f"the smoke test failed: {type(error).__name__}: {error}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS"):  # shown beside the run, without opening its log
            print(f"::error title=smoke test::{type(error).__name__}: {error}", flush=True)
        subprocess.run(
            ["docker", "compose", "-p", PROJECT, *FILES, "logs", "--tail", "60"],
            cwd=ROOT,
            env={**os.environ, **ENVIRONMENT},
            check=False,
        )
        return 1
    finally:
        compose("down", "--volumes", "--remove-orphans")
    print("The compose stack works.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
