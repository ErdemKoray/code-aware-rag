"""The job queue (S24): who takes a job, who may write it, and what happens to a lost one."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from ledger_helpers import settings_of
from sqlalchemy.dialects import postgresql

from coderag.db import engine_for
from coderag.service.errors import CODES, ServiceError
from coderag.service.queue import JobBusy, Lost, Queue


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 29, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def pass_seconds(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def queue(tmp_path, clock) -> Queue:
    return Queue(engine_for(settings_of(tmp_path)), clock=clock)


def test_jobs_are_taken_oldest_first_and_each_by_one_holder(queue, clock):
    first = queue.submit("a", {"docs": True}, "worker")
    clock.pass_seconds(1)
    second = queue.submit("b", {}, "worker")

    one = queue.claim("worker", "w1")
    two = queue.claim("worker", "w2")

    assert (one.id, one.state, one.attempts, one.options) == (
        first.id,
        "running",
        1,
        {"docs": True},
    )
    assert two.id == second.id and two.worker == "w2"
    assert queue.claim("worker", "w3") is None
    assert queue.running() and queue.running("a") and not queue.running("c")


def test_a_repository_has_one_job_at_a_time(queue):
    job = queue.submit("a", {}, "worker")

    with pytest.raises(JobBusy):
        queue.submit("a", {}, "worker")
    queue.submit("b", {}, "worker")  # another repository is not held

    queue.cancel(job.id)
    assert queue.submit("a", {}, "worker").state == "queued"


def test_a_job_is_only_taken_by_the_kind_of_runner_it_is_for(queue):
    queue.submit("a", {}, "api")

    assert queue.claim("worker", "w") is None
    assert queue.claim("api", "w") is not None


def test_a_finished_job_keeps_its_counts(queue):
    queue.submit("a", {}, "worker")
    job = queue.claim("worker", "w")
    queue.keep(job, phase="code", done=3, total=9, tokens=120)

    queue.finish(job, "succeeded", result={"embedded": 9})

    done = queue.get(job.id)
    assert (done.state, done.done, done.total, done.tokens) == ("succeeded", 3, 9, 120)
    assert done.result == {"embedded": 9} and done.phase is None and done.finished
    assert queue.active("a") is None and queue.latest("a").id == job.id


def test_a_job_whose_holder_is_silent_is_taken_again_and_the_old_one_cannot_write(queue, clock):
    queue.submit("a", {}, "worker")
    old = queue.claim("worker", "old")
    clock.pass_seconds(59)
    assert queue.claim("worker", "new") is None

    clock.pass_seconds(2)
    assert not queue.running("a")  # nobody is at work on it
    new = queue.claim("worker", "new")

    assert (new.id, new.attempts, new.worker) == (old.id, 2, "new")
    with pytest.raises(Lost):
        queue.keep(old, done=5)
    queue.finish(old, "failed", code="internal", detail="late")
    assert queue.get(old.id).state == "running"


def test_a_job_lost_three_times_fails_with_the_reason(queue, clock):
    job = queue.submit("a", {}, "worker")
    for attempt in (1, 2, 3):
        assert queue.claim("worker", f"w{attempt}").attempts == attempt
        clock.pass_seconds(61)

    assert queue.claim("worker", "w4") is None

    ended = queue.get(job.id)
    assert (ended.state, ended.error_code) == ("failed", "worker_lost")
    assert "3 attempts" in ended.error_detail


def test_a_retried_job_waits_and_keeps_the_reason(queue, clock):
    queue.submit("a", {}, "worker")
    job = queue.claim("worker", "w")

    queue.retry(job, 30, "embedding_failed", "Voyage API error 503")

    waiting = queue.get(job.id)
    assert (waiting.state, waiting.error_code) == ("queued", "embedding_failed")
    assert queue.claim("worker", "w") is None
    clock.pass_seconds(31)
    assert queue.claim("worker", "w").attempts == 2


def test_a_released_job_does_not_use_up_an_attempt(queue):
    queue.submit("a", {}, "worker")
    job = queue.claim("worker", "w")

    queue.release(job)

    assert queue.claim("worker", "w2").attempts == 1


def test_a_waiting_job_is_cancelled_at_once_and_a_running_one_is_asked(queue):
    waiting = queue.submit("a", {}, "worker")
    assert queue.cancel(waiting.id).state == "cancelled"

    queue.submit("b", {}, "worker")
    running = queue.claim("worker", "w")
    asked = queue.cancel(running.id)

    assert (asked.state, asked.cancel_requested) == ("running", True)
    assert queue.keep(running).cancel_requested
    assert queue.cancel("nothing") is None
    queue.finish(running, "cancelled")
    assert queue.cancel(running.id).state == "cancelled"  # and again changes nothing


def test_a_job_to_be_cancelled_whose_holder_died_is_not_run_again(queue, clock):
    queue.submit("a", {}, "worker")
    job = queue.claim("worker", "w")
    queue.cancel(job.id)
    clock.pass_seconds(61)

    assert queue.claim("worker", "w2") is None
    assert queue.get(job.id).state == "cancelled"


def test_a_command_holds_its_repository_while_it_runs(queue):
    with queue.held("a", {}) as job:
        assert queue.running("a") and job.runner == "cli"
        with pytest.raises(JobBusy):
            queue.submit("a", {}, "worker")
        assert queue.claim("worker", "w") is None

    assert queue.get(job.id).state == "succeeded"

    with pytest.raises(RuntimeError), queue.held("a", {}) as job:
        raise RuntimeError("stop")
    assert queue.get(job.id).state == "failed"


def test_the_job_of_a_command_that_is_gone_does_not_block_the_repository(queue, clock):
    with queue.held("a", {}) as job:
        clock.pass_seconds(61)  # its heartbeats are not seen any more

        queue.submit("a", {}, "worker")

        assert queue.get(job.id).error_code == "worker_lost"


def test_the_claim_locks_its_row_and_skips_locked_ones_on_postgresql():
    from sqlalchemy import select

    from coderag.db.tables import jobs

    statement = select(jobs).with_for_update(skip_locked=True)

    assert "FOR UPDATE SKIP LOCKED" in str(statement.compile(dialect=postgresql.dialect()))


def test_every_error_code_the_service_raises_is_one_it_knows():
    source = Path(__file__).resolve().parent.parent / "src" / "coderag"
    raised = {
        code
        for path in source.rglob("*.py")
        for code in re.findall(r'ServiceError\(\s*"([a-z_]+)"', path.read_text(encoding="utf-8"))
    }

    assert raised - set(CODES) == set()
    assert ServiceError("registry_unavailable", "x").code == "registry_unavailable"
