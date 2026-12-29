"""The job queue (S24): index jobs in a table of the database, PostgreSQL or the SQLite file.

A job goes queued -> running -> succeeded, failed or cancelled. A running job goes back to queued
when it is tried again after a failure that may pass, when its worker is stopped, and, by being
taken again, when its worker dies.

A running job belongs to the holder that took it and to that attempt: every write of a holder says
both, so one that lost the job cannot change it (`Lost`). The holder keeps its lease by a
heartbeat; a running job without one for `LEASE_SECONDS` may be taken again, up to `MAX_ATTEMPTS`
times. A repository has at most one job that is queued or running (a partial unique index).

Who runs a job (`runner`): `worker` (`rag worker`, with a Qdrant server), `api` (the service
itself, when the index is a local folder only it can open) or `cli` (`rag index` holds its
repository this way while it runs; such a job is never taken over).
"""

import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import Engine, and_, insert, or_, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from coderag.config import Settings
from coderag.db import engine_for
from coderag.db.tables import jobs

Runner = Literal["worker", "api", "cli"]
State = Literal["queued", "running", "succeeded", "failed", "cancelled"]

ACTIVE: tuple[State, ...] = ("queued", "running")
FINISHED: tuple[State, ...] = ("succeeded", "failed", "cancelled")
MAX_ATTEMPTS = 3
LEASE_SECONDS = 60.0
HEARTBEAT_SECONDS = 10.0
DETAIL_LIMIT = 2000


class JobBusy(Exception):
    """The repository has a job that is queued or running."""


class Lost(Exception):
    """The job is no longer held by this holder."""


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    repo: str
    runner: str
    state: State
    options: dict[str, Any]
    phase: str | None
    done: int
    total: int
    tokens: int
    attempts: int
    cancel_requested: bool
    recreated: tuple[str, ...]
    worker: str | None
    retry_at: float | None
    error_code: str | None
    error_detail: str | None
    result: dict[str, Any] | None
    created: float
    started: float | None
    finished: float | None


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _seconds(value: datetime | None) -> float | None:
    if value is None:
        return None
    # SQLite gives the time back without its zone; everything written is UTC
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).timestamp()


def _job(row: Any) -> Job:
    return Job(
        id=row.id,
        repo=row.repo,
        runner=row.runner,
        state=row.state,
        options=dict(row.options),
        phase=row.phase,
        done=row.done,
        total=row.total,
        tokens=row.tokens,
        attempts=row.attempts,
        cancel_requested=row.cancel_requested,
        recreated=tuple(row.recreated),
        worker=row.worker,
        retry_at=_seconds(row.retry_at),
        error_code=row.error_code,
        error_detail=row.error_detail,
        result=row.result,
        created=_seconds(row.created) or 0.0,
        started=_seconds(row.started),
        finished=_seconds(row.finished),
    )


def _held_by(job: Job) -> Any:
    return and_(
        jobs.c.id == job.id,
        jobs.c.worker == job.worker,
        jobs.c.attempts == job.attempts,
        jobs.c.state == "running",
    )


class Queue:
    def __init__(
        self,
        engine: Engine,
        *,
        lease_seconds: float = LEASE_SECONDS,
        max_attempts: int = MAX_ATTEMPTS,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._engine = engine
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self._clock = clock

    @classmethod
    def from_settings(cls, settings: Settings, **options: Any) -> "Queue":
        return cls(engine_for(settings), **options)

    def _expired(self) -> datetime:
        """A heartbeat older than this has lost its lease."""
        return self._clock() - timedelta(seconds=self.lease_seconds)

    # --- submitting and asking --------------------------------------------------------------

    def submit(self, repo: str, options: Mapping[str, Any], runner: Runner) -> Job:
        """Queue a job; `JobBusy` when the repository has one already."""
        return self._add(repo, options, runner, worker=None)

    def _add(
        self, repo: str, options: Mapping[str, Any], runner: Runner, worker: str | None
    ) -> Job:
        self.drop_abandoned()
        now = self._clock()
        job_id = uuid.uuid4().hex[:12]
        holding = worker is not None
        try:
            with self._engine.begin() as connection:
                connection.execute(
                    insert(jobs).values(
                        id=job_id,
                        repo=repo,
                        runner=runner,
                        state="running" if holding else "queued",
                        options=dict(options),
                        done=0,
                        total=0,
                        tokens=0,
                        attempts=1 if holding else 0,
                        cancel_requested=False,
                        recreated=[],
                        worker=worker,
                        heartbeat=now if holding else None,
                        created=now,
                        started=now if holding else None,
                    )
                )
        except IntegrityError as error:
            raise JobBusy("an index job of this repository is queued or running") from error
        found = self.get(job_id)
        assert found is not None
        return found

    def get(self, job_id: str) -> Job | None:
        with self._engine.begin() as connection:
            row = connection.execute(select(jobs).where(jobs.c.id == job_id)).first()
        return None if row is None else _job(row)

    def listed(self, repo: str | None = None, limit: int = 20) -> list[Job]:
        """The newest jobs first, of all or of one repository."""
        query = select(jobs).order_by(jobs.c.created.desc(), jobs.c.id.desc()).limit(limit)
        if repo is not None:
            query = query.where(jobs.c.repo == repo)
        with self._engine.begin() as connection:
            return [_job(row) for row in connection.execute(query)]

    def latest(self, repo: str | None = None) -> Job | None:
        return next(iter(self.listed(repo, limit=1)), None)

    def active(self, repo: str) -> Job | None:
        """The job of a repository that is queued or running."""
        with self._engine.begin() as connection:
            row = connection.execute(
                select(jobs).where(jobs.c.repo == repo, jobs.c.state.in_(ACTIVE))
            ).first()
        return None if row is None else _job(row)

    def running(self, repo: str | None = None) -> bool:
        """Whether a job is being run now (one whose holder is gone is not)."""
        query = select(jobs.c.id).where(jobs.c.state == "running")
        query = query.where(jobs.c.heartbeat >= self._expired()).limit(1)
        if repo is not None:
            query = query.where(jobs.c.repo == repo)
        with self._engine.begin() as connection:
            return connection.execute(query).first() is not None

    # --- taking and holding -----------------------------------------------------------------

    def claim(self, runner: Runner, worker: str) -> Job | None:
        """Take the oldest job that is waiting, or whose holder is gone; None when there is none.

        A job abandoned `max_attempts` times, or asked to be cancelled, is ended instead.
        """
        while True:
            now = self._clock()
            with self._engine.begin() as connection:
                waiting = and_(
                    jobs.c.state == "queued",
                    jobs.c.runner == runner,
                    or_(jobs.c.retry_at.is_(None), jobs.c.retry_at <= now),
                )
                abandoned = and_(
                    jobs.c.state == "running",
                    jobs.c.runner == runner,
                    jobs.c.heartbeat < self._expired(),
                )
                row = connection.execute(
                    select(jobs)
                    .where(or_(waiting, abandoned))
                    .order_by(jobs.c.created, jobs.c.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                ).first()
                if row is None:
                    return None
                if row.state == "running" and row.cancel_requested:
                    self._end(connection, row.id, "cancelled")
                    continue
                if row.state == "running" and row.attempts >= self.max_attempts:
                    self._end(
                        connection,
                        row.id,
                        "failed",
                        "worker_lost",
                        f"the worker stopped answering in each of {row.attempts} attempts",
                    )
                    continue
                connection.execute(
                    update(jobs)
                    .where(jobs.c.id == row.id)
                    .values(
                        state="running",
                        worker=worker,
                        heartbeat=now,
                        retry_at=None,
                        attempts=row.attempts + 1,
                        started=row.started or now,
                    )
                )
                taken = connection.execute(select(jobs).where(jobs.c.id == row.id)).one()
            return _job(taken)

    def drop_abandoned(self) -> None:
        """Fail the jobs of commands that are gone: nobody takes them over."""
        with self._engine.begin() as connection:
            gone = connection.execute(
                select(jobs.c.id).where(
                    jobs.c.state == "running",
                    jobs.c.runner == "cli",
                    jobs.c.heartbeat < self._expired(),
                )
            ).all()
            for row in gone:
                self._end(connection, row.id, "failed", "worker_lost", "the command stopped")

    def keep(self, job: Job, **values: Any) -> Job:
        """Renew the lease of a held job and write what is given; the job as it is now.

        `Lost` when the job is no longer this holder's.
        """
        with self._engine.begin() as connection:
            changed = connection.execute(
                update(jobs).where(_held_by(job)).values(heartbeat=self._clock(), **values)
            ).rowcount
            if not changed:
                raise Lost(job.id)
            return _job(connection.execute(select(jobs).where(jobs.c.id == job.id)).one())

    def recreated(self, job: Job, collection: str) -> None:
        """Note that a collection has been made anew, so another attempt does not drop it."""
        current = self.keep(job)
        self.keep(job, recreated=[*current.recreated, collection])

    # --- ending ------------------------------------------------------------------------------

    def _end(
        self,
        connection: Connection,
        job_id: str,
        state: State,
        code: str | None = None,
        detail: str | None = None,
    ) -> None:
        connection.execute(
            update(jobs)
            .where(jobs.c.id == job_id)
            .values(
                state=state,
                phase=None,
                retry_at=None,
                error_code=code,
                error_detail=detail[:DETAIL_LIMIT] if detail else None,
                finished=self._clock(),
            )
        )

    def finish(
        self,
        job: Job,
        state: State,
        *,
        result: Mapping[str, Any] | None = None,
        code: str | None = None,
        detail: str | None = None,
    ) -> None:
        """End a held job (nothing happens when it is no longer held)."""
        with self._engine.begin() as connection:
            changed = connection.execute(
                update(jobs)
                .where(_held_by(job))
                .values(result=None if result is None else dict(result))
            ).rowcount
            if changed:
                self._end(connection, job.id, state, code, detail)

    def retry(self, job: Job, delay: float, code: str, detail: str) -> None:
        """Put a held job back, to be tried again after `delay` seconds; the reason stays."""
        with self._engine.begin() as connection:
            connection.execute(
                update(jobs)
                .where(_held_by(job))
                .values(
                    state="queued",
                    phase=None,
                    worker=None,
                    retry_at=self._clock() + timedelta(seconds=delay),
                    error_code=code,
                    error_detail=detail[:DETAIL_LIMIT],
                )
            )

    def release(self, job: Job) -> None:
        """Give a held job back because the holder is stopping: the attempt does not count."""
        with self._engine.begin() as connection:
            connection.execute(
                update(jobs)
                .where(_held_by(job))
                .values(state="queued", phase=None, worker=None, attempts=job.attempts - 1)
            )

    def cancel(self, job_id: str) -> Job | None:
        """Cancel a job: at once when nothing runs it, else its holder is asked to stop."""
        with self._engine.begin() as connection:
            row = connection.execute(
                select(jobs, (jobs.c.heartbeat < self._expired()).label("expired"))
                .where(jobs.c.id == job_id)
                .with_for_update()
            ).first()
            if row is None:
                return None
            if row.state in ACTIVE:
                connection.execute(
                    update(jobs).where(jobs.c.id == job_id).values(cancel_requested=True)
                )
                if row.state == "queued" or row.expired:
                    self._end(connection, job_id, "cancelled")
        return self.get(job_id)

    # --- holding a repository from a command ------------------------------------------------

    @contextmanager
    def held(
        self, repo: str, options: Mapping[str, Any], every: float = HEARTBEAT_SECONDS
    ) -> Iterator[Job]:
        """Hold a repository for a command that indexes it itself: no job of it can be queued
        meanwhile. `JobBusy` when there is one already."""
        job = self._add(repo, options, "cli", worker=f"cli-{uuid.uuid4().hex[:8]}")
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(every):
                try:
                    self.keep(job)
                except Lost:
                    return
                except Exception:  # a database that is away for a moment: try again
                    continue

        thread = threading.Thread(target=beat, daemon=True)
        thread.start()
        try:
            yield job
        except BaseException as error:
            detail = f"the command did not finish ({type(error).__name__})"
            self.finish(job, "failed", code="internal", detail=detail)
            raise
        else:
            self.finish(job, "succeeded")
        finally:
            stop.set()
            thread.join(timeout=5)
