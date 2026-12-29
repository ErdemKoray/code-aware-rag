"""Measures the job queue (S24) without a key: made-up repositories, a fake embedder that waits as
long as a request would, a SQLite database and Qdrant in memory. Nothing is sent and nothing costs.

    uv run python scripts/measure_jobs.py [--delay SECONDS]

It prints a JSON object:

- side_by_side: the seconds from the first start to the last finish of three index jobs, run by a
  worker that takes one at a time and by one that takes three.
- crash: the chunks embedded by the attempt that takes over from a worker that died after two
  groups. The death is an exception nothing handles; the smoke test kills a real container.
- refused: the calls to the embedder of a job whose repository is over a limit.

It writes only into a folder of its own under data/out/.
"""

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from qdrant_client import QdrantClient

from coderag.config import Settings
from coderag.db import engine_for
from coderag.embed.fake import FakeEmbedder
from coderag.repos import Registry, new_repo
from coderag.service.queue import Queue
from coderag.service.worker import Worker

REPOS = ("alpha", "beta", "gamma")
FUNCTIONS = 300  # one chunk each: five groups of 64, and one call for the documentation
DIM = 8


class Waiting(FakeEmbedder):
    """Takes `delay` seconds a call, and dies at call number `dies_at`."""

    def __init__(self, delay: float, dies_at: int = 0) -> None:
        super().__init__(dim=DIM, model="measure")
        self.delay, self.dies_at, self.made = delay, dies_at, 0

    def embed_documents(self, texts):
        self.made += 1
        if self.made == self.dies_at:
            raise Death
        time.sleep(self.delay)
        return super().embed_documents(texts)


class Death(BaseException):
    """Stands for a process that is gone."""


class Clients:
    """One in-memory Qdrant per repository, which outlives the job that closes it."""

    def __init__(self) -> None:
        self.made: dict[str | None, QdrantClient] = {}

    def __call__(self, settings: Settings) -> QdrantClient:
        client = self.made.get(settings.repo_id)
        if client is None:
            client = self.made[settings.repo_id] = QdrantClient(":memory:")
            client.close = lambda: None  # type: ignore[method-assign]
        return client


def settings_in(folder: Path, **more: object) -> Settings:
    """Settings whose database, caches and repositories are all inside `folder`."""
    for name in ("DATABASE_URL", "QDRANT_URL"):
        os.environ.pop(name, None)
    index = folder / "index"
    index.mkdir(parents=True, exist_ok=True)
    return Settings(
        _env_file=None,
        index_dir=index,
        database_path=index / "coderag.sqlite",
        voyage_model="measure",
        embedding_dim=DIM,
        **more,
    )


def add_repositories(settings: Settings, folder: Path, names: tuple[str, ...]) -> None:
    for name in names:
        root = folder / name
        (root / "app").mkdir(parents=True)
        source = "".join(
            f"def {name}_{n}(value):\n    return value + {n}\n\n\n" for n in range(FUNCTIONS)
        )
        (root / "app" / "main.py").write_bytes(source.encode())
        (root / "README.md").write_bytes(f"# {name}\n\nHow to use {name}.\n".encode())
        Registry.from_settings(settings).add(new_repo(settings, name, root))


def side_by_side(folder: Path, delay: float, at_a_time: int) -> float:
    settings = settings_in(folder, worker_concurrency=at_a_time)
    add_repositories(settings, folder, REPOS)
    queue = Queue(engine_for(settings))
    jobs = [queue.submit(name, {}, "worker") for name in REPOS]
    worker = Worker(
        settings,
        lambda _: Waiting(delay),
        queue=queue,
        client_factory=Clients(),
        poll_seconds=0.02,
    )
    stop = threading.Event()
    running = threading.Thread(target=worker.run, args=(stop,))
    running.start()
    try:
        while any(queue.get(job.id).state in ("queued", "running") for job in jobs):
            time.sleep(0.05)
    finally:
        stop.set()
        running.join()
    ended = [queue.get(job.id) for job in jobs]
    if failed := [job.error_detail for job in ended if job.state != "succeeded"]:
        raise RuntimeError(f"jobs failed: {failed}")
    return max(job.finished for job in ended) - min(job.started for job in ended)


def crash(folder: Path, delay: float) -> dict[str, int]:
    settings = settings_in(folder)
    add_repositories(settings, folder, REPOS[:1])
    ahead = [timedelta()]
    queue = Queue(engine_for(settings), clock=lambda: datetime.now(UTC) + ahead[0])
    queue.submit(REPOS[0], {}, "worker")
    clients = Clients()
    first = Waiting(delay, dies_at=3)
    try:
        Worker(settings, lambda _: first, queue=queue, client_factory=clients).run_one()
    except Death:
        pass
    ahead[0] = timedelta(seconds=61)  # the lease of the dead worker is over
    second = Waiting(delay)
    done = Worker(settings, lambda _: second, queue=queue, client_factory=clients).run_one()
    if done is None or done.state != "succeeded":
        raise RuntimeError("the job did not finish")
    chunks = done.result["points_stored"] + done.result["documents"]["points_stored"]
    return {
        "chunks": chunks,
        "stored_before_the_death": first.stats.texts,
        "embedded_by_the_second_attempt": second.stats.texts,
        "embedded_twice": first.stats.texts + second.stats.texts - chunks,
    }


def refused(folder: Path) -> dict[str, object]:
    settings = settings_in(folder, repo_max_tokens=100)
    add_repositories(settings, folder, REPOS[:1])
    queue = Queue(engine_for(settings))
    queue.submit(REPOS[0], {}, "worker")
    embedder = Waiting(0)
    done = Worker(settings, lambda _: embedder, queue=queue, client_factory=Clients()).run_one()
    return {"error": done.error_code, "attempts": done.attempts, "calls": embedder.stats.calls}


def measure(out: Path, delay: float) -> dict[str, object]:
    out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="measure_jobs-", dir=out))
    return {
        "delay_seconds_per_call": delay,
        "side_by_side": {
            f"{n}_at_a_time": round(side_by_side(folder / f"at{n}", delay, n), 1) for n in (1, 3)
        },
        "crash": crash(folder / "crash", delay),
        "refused": refused(folder / "refused"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--delay", type=float, default=1.0, help="seconds an embedding call takes")
    args = parser.parse_args()
    out = Path(__file__).resolve().parent.parent / "data" / "out"
    print(json.dumps(measure(out, args.delay), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
