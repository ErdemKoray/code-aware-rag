"""The index jobs of the service: into the queue, and, with a local index folder, run here (S24).

With a Qdrant server the jobs are `rag worker`'s to run and the service only queues them and tells
about them. A local folder can be opened by one process only, the service, so it runs them itself,
one at a time, on a thread that is started with the first job (and by `resume` for jobs a stopped
service left behind). The jobs are in the database, so they are known after a restart.
"""

import logging
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from coderag.config import Settings
from coderag.service.queue import FINISHED, Job, Queue, Runner

log = logging.getLogger(__name__)

IDLE_SECONDS = 0.5  # how often the local thread looks for a job that waits to be tried again

# Runs one claimed job to its end; the event says that the service is stopping.
Execute = Callable[[Queue, Job, threading.Event], None]


class Jobs:
    def __init__(self, settings: Settings, execute: Execute | None) -> None:
        """`execute` runs a job here; None leaves the jobs to the worker."""
        self._settings = settings
        self._execute = execute
        self._queue: Queue | None = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()

    @property
    def runner(self) -> Runner:
        return "worker" if self._execute is None else "api"

    @property
    def queue(self) -> Queue:
        with self._lock:
            if self._queue is None:
                self._queue = Queue.from_settings(self._settings)
            return self._queue

    def submit(self, repo: str, options: Mapping[str, Any]) -> Job:
        """Queue a job; `JobBusy` when the repository has one already."""
        job = self.queue.submit(repo, options, self.runner)
        self.resume()
        return job

    def resume(self) -> None:
        """Run what is waiting, when this process is the one to do it."""
        if self._execute is None:
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
        self._wake.set()

    def _loop(self) -> None:
        assert self._execute is not None
        holder = f"api-{uuid.uuid4().hex[:8]}"
        while not self._stop.is_set():
            self._wake.clear()
            try:
                job = self.queue.claim("api", holder)
                if job is not None:
                    self._execute(self.queue, job, self._stop)
                    continue
            except Exception as error:  # the database is away: look again
                log.warning("cannot take or end a job (%s)", type(error).__name__)
            self._wake.wait(IDLE_SECONDS)

    def get(self, job_id: str) -> Job | None:
        return self.queue.get(job_id)

    def latest(self, repo: str | None = None) -> Job | None:
        """The job queued last, of all or of one repository."""
        return self.queue.latest(repo)

    def wait(self, job_id: str, timeout: float = 10.0) -> Job | None:
        """Block until the job is over (for tests and scripts)."""
        deadline = time.monotonic() + timeout
        job = self.get(job_id)
        while job is not None and job.state not in FINISHED and time.monotonic() < deadline:
            time.sleep(0.01)
            job = self.get(job_id)
        return job

    def close(self) -> None:
        """Stop the local thread; a job it runs goes back to the queue after the group in hand."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=60)
