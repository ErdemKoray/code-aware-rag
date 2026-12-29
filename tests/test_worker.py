"""The worker (S24): jobs side by side, a refused repository, failures, cancelling and a worker
that dies."""

import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from job_helpers import FUNCTIONS, Clients, Counting, job_env, make_repo

from coderag.db import engine_for
from coderag.embed.base import EmbeddingError
from coderag.repos import Registry
from coderag.service.queue import Queue
from coderag.service.worker import Worker

CHUNKS = FUNCTIONS + 1  # and one section of documentation


class Clock:
    def __init__(self) -> None:
        self.ahead = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.ahead


@pytest.fixture
def settings(monkeypatch):
    return job_env(monkeypatch)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def queue(settings, clock):
    return Queue(engine_for(settings), clock=clock)


@pytest.fixture
def clients():
    return Clients()


def worker(settings, queue, clients, embedder, **options) -> Worker:
    return Worker(
        settings,
        lambda _: embedder,
        queue=queue,
        client_factory=clients,
        poll_seconds=0.02,
        **options,
    )


def incomplete(settings, repo) -> bool:
    return Registry.from_settings(settings).incomplete_since(repo) is not None


def test_a_job_indexes_the_repository_and_tells_how_far_it_is(settings, queue, clients, tmp_path):
    make_repo(settings, tmp_path, "one")
    queue.submit("one", {}, "worker")

    done = worker(settings, queue, clients, Counting()).run_one()

    assert (done.state, done.done, done.total) == ("succeeded", CHUNKS, CHUNKS)
    assert done.result["embedded"] == FUNCTIONS and done.tokens > 0
    assert clients.points("one") == FUNCTIONS and not incomplete(settings, "one")


def test_three_jobs_run_at_the_same_time(settings, queue, clients, tmp_path):
    together = threading.Barrier(3, timeout=30)  # passed only when three are embedding at once

    class Meeting(Counting):
        def __init__(self):
            super().__init__()
            self.met = False

        def embed_documents(self, texts):
            if not self.met:
                self.met = True
                together.wait()
            return super().embed_documents(texts)

    repos = [make_repo(settings, tmp_path, name, functions=5) for name in ("a", "b", "c")]
    jobs = [queue.submit(repo, {}, "worker") for repo in repos]
    made = Worker(
        settings, lambda _: Meeting(), queue=queue, client_factory=clients, poll_seconds=0.02
    )
    stop = threading.Event()
    running = threading.Thread(target=made.run, args=(stop,))
    running.start()
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if all(queue.get(job.id).state in ("succeeded", "failed") for job in jobs):
                break
            time.sleep(0.05)
    finally:
        stop.set()
        running.join(timeout=30)

    assert made.concurrency == 3
    assert [queue.get(job.id).state for job in jobs] == ["succeeded"] * 3, [
        queue.get(job.id).error_detail for job in jobs
    ]


@pytest.mark.parametrize(("name", "value"), [("REPO_MAX_TOKENS", "100"), ("REPO_MAX_FILES", "1")])
def test_a_repository_over_a_limit_fails_at_once_with_the_reason(
    monkeypatch, settings, queue, clients, tmp_path, name, value
):
    make_repo(settings, tmp_path, "one")
    monkeypatch.setenv(name, value)
    queue.submit("one", {}, "worker")
    embedder = Counting()

    done = worker(job_env(monkeypatch), queue, clients, embedder).run_one()

    assert (done.state, done.error_code, done.attempts) == ("failed", "repo_too_large", 1)
    assert name in done.error_detail
    assert embedder.stats.calls == 0 and not incomplete(settings, "one")


class Failing(Counting):
    """Fails at the second group, `times` times."""

    def __init__(self, error: EmbeddingError, times: int) -> None:
        super().__init__()
        self.error, self.left, self.stored = error, times, 0

    def embed_documents(self, texts):
        if self.stored and self.left:
            self.left -= 1
            raise self.error
        self.stored += len(texts)
        return super().embed_documents(texts)


def test_a_failure_that_may_pass_is_tried_again_after_a_wait_that_doubles(
    settings, queue, clock, clients, tmp_path
):
    make_repo(settings, tmp_path, "one")
    queue.submit("one", {}, "worker")
    embedder = Failing(EmbeddingError("Voyage API error 503", transient=True), times=2)
    made = worker(settings, queue, clients, embedder)

    first = made.run_one()

    assert (first.state, first.error_code) == ("queued", "embedding_failed")
    assert 25 < first.retry_at - time.time() <= 30
    assert made.run_one() is None and incomplete(settings, "one")  # it waits
    clock.ahead += timedelta(seconds=31)
    second = made.run_one()
    assert second.state == "queued" and 55 < second.retry_at - clock().timestamp() <= 60
    clock.ahead += timedelta(seconds=61)
    third = made.run_one()

    assert (third.state, third.attempts) == ("succeeded", 3)
    assert third.error_code is None and not incomplete(settings, "one")
    assert embedder.texts == FUNCTIONS + 1  # nothing was embedded twice


def test_after_three_attempts_the_job_stays_failed_with_the_reason(
    settings, queue, clock, clients, tmp_path
):
    make_repo(settings, tmp_path, "one")
    job = queue.submit("one", {}, "worker")
    embedder = Failing(EmbeddingError("Voyage API error 429", transient=True), times=100)
    made = worker(settings, queue, clients, embedder)

    for _ in range(3):
        made.run_one()
        clock.ahead += timedelta(seconds=200)

    assert made.run_one() is None
    ended = queue.get(job.id)
    assert (ended.state, ended.attempts, ended.error_code) == ("failed", 3, "embedding_failed")
    assert "429" in ended.error_detail and "tried 3 times" in ended.error_detail
    assert incomplete(settings, "one")


@pytest.mark.parametrize(
    "error",
    [
        EmbeddingError("Voyage API error 401 (check VOYAGE_API_KEY)"),
        EmbeddingError("Voyage API error 400: bad input"),
    ],
)
def test_a_lasting_failure_ends_the_job_at_once(settings, queue, clients, tmp_path, error):
    make_repo(settings, tmp_path, "one")
    queue.submit("one", {}, "worker")

    done = worker(settings, queue, clients, Failing(error, times=1)).run_one()

    assert (done.state, done.attempts) == ("failed", 1)
    assert str(error) in done.error_detail


class Interrupting(Counting):
    """Does something to the job while its second group is being embedded."""

    def __init__(self, do) -> None:
        super().__init__()
        self.do, self.calls_made = do, 0

    def embed_documents(self, texts):
        self.calls_made += 1
        if self.calls_made == 2:
            self.do()
        return super().embed_documents(texts)


def test_a_cancelled_job_stops_between_groups_and_marks_the_repository(
    settings, queue, clients, tmp_path
):
    make_repo(settings, tmp_path, "one")
    job = queue.submit("one", {}, "worker")

    done = worker(settings, queue, clients, Interrupting(lambda: queue.cancel(job.id))).run_one()

    assert done.state == "cancelled" and done.done == 128  # the group in hand is stored first
    assert clients.points("one") == 128 and incomplete(settings, "one")

    queue.submit("one", {}, "worker")
    again = Counting()
    whole = worker(settings, queue, clients, again).run_one()

    assert whole.state == "succeeded" and again.texts == FUNCTIONS - 128 + 1
    assert clients.points("one") == FUNCTIONS and not incomplete(settings, "one")


def test_a_stopping_worker_gives_the_job_back(settings, queue, clients, tmp_path):
    make_repo(settings, tmp_path, "one")
    queue.submit("one", {}, "worker")
    stop = threading.Event()

    given = worker(settings, queue, clients, Interrupting(stop.set)).run_one(stop=stop)

    assert (given.state, given.attempts, given.worker) == ("queued", 0, None)


class Death(BaseException):
    """Stands for a process that is gone: nothing handles it."""


def die() -> None:
    raise Death


def test_another_worker_goes_on_where_a_dead_one_stopped(settings, queue, clock, clients, tmp_path):
    make_repo(settings, tmp_path, "one")
    job = queue.submit("one", {}, "worker")
    with pytest.raises(Death):
        worker(settings, queue, clients, Interrupting(die)).run_one()
    assert queue.get(job.id).state == "running" and incomplete(settings, "one")

    clock.ahead += timedelta(seconds=61)
    second = Counting()
    done = worker(settings, queue, clients, second).run_one()

    assert (done.state, done.attempts) == ("succeeded", 2)
    assert second.texts == FUNCTIONS - 64 + 1  # the stored group is not embedded again
    assert clients.points("one") == FUNCTIONS and not incomplete(settings, "one")


def test_another_attempt_of_a_recreate_does_not_drop_the_collection_again(
    settings, queue, clock, clients, tmp_path
):
    make_repo(settings, tmp_path, "one")
    queue.submit("one", {}, "worker")
    worker(settings, queue, clients, Counting()).run_one()
    job = queue.submit("one", {"recreate": True}, "worker")
    with pytest.raises(Death):
        worker(settings, queue, clients, Interrupting(die)).run_one()
    assert queue.get(job.id).recreated == ("repo_one",)

    clock.ahead += timedelta(seconds=61)
    second = Counting()
    done = worker(settings, queue, clients, second).run_one()

    # the code goes on; the documentation had not been made anew yet, so it is now
    assert done.state == "succeeded" and second.texts == FUNCTIONS - 64 + 1
    assert queue.get(job.id).recreated == ("repo_one", "repo_one_docs")
    assert clients.points("one") == FUNCTIONS


def test_a_killed_worker_process_loses_no_stored_group(monkeypatch, settings, tmp_path):
    make_repo(settings, tmp_path, "one")
    queue = Queue(engine_for(settings), lease_seconds=2.0)
    job = queue.submit("one", {}, "worker")
    log = tmp_path / "embedded.log"
    tests = Path(__file__).parent
    child = subprocess.Popen(
        [sys.executable, str(tests / "worker_process.py"), str(log)],
        env={**os.environ, "PYTHONPATH": str(tests)},
        cwd=Path.cwd(),
    )
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and child.poll() is None:
            if log.is_file() and "hanging" in log.read_text(encoding="utf-8"):
                break
            time.sleep(0.05)
    finally:
        child.kill()  # no handler runs, nothing is given back
        child.wait(timeout=30)
    assert log.read_text(encoding="utf-8").split() == ["64", "hanging"]
    assert queue.get(job.id).state == "running"

    time.sleep(2.5)  # its lease runs out
    second = Counting()
    done = Worker(settings, lambda _: second, queue=queue).run_one()

    assert (done.state, done.attempts) == ("succeeded", 2), done.error_detail
    assert second.texts == FUNCTIONS - 64 + 1
    assert done.result["points_stored"] == FUNCTIONS


def test_without_a_qdrant_server_the_worker_takes_no_job(settings, queue, tmp_path):
    from coderag.service import worker as module

    make_repo(settings, tmp_path, "one")
    job = queue.submit("one", {}, "worker")
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()

    module.run(settings, stop, lambda _: Counting(), interval=0.01)

    assert queue.get(job.id).state == "queued"
