"""Index jobs run in the background, one at a time, and can be asked about (S16).

A job is a thread running a function that reports progress. Only one job runs at once (a second
request is refused with `index_busy`); the last few are kept in memory for status queries, so a
restart of the service forgets them (what they did stays in the index and the manifest).
"""

import logging
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from coderag.service.errors import ServiceError

State = Literal["running", "succeeded", "failed"]
KEPT = 20


@dataclass
class Job:
    id: str
    options: dict[str, Any]
    state: State = "running"
    created: float = field(default_factory=time.time)
    finished: float | None = None
    done: int = 0
    total: int = 0
    result: dict[str, Any] | None = None
    error: ServiceError | None = None

    def progress(self, done: int, total: int) -> None:
        self.done, self.total = done, total


JobFunction = Callable[[Job], dict[str, Any]]
log = logging.getLogger(__name__)


class JobRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, Job] = OrderedDict()

    def start(self, options: dict[str, Any], function: JobFunction) -> Job:
        with self._lock:
            if any(job.state == "running" for job in self._jobs.values()):
                raise ServiceError("index_busy", "an index job is already running")
            job = Job(uuid.uuid4().hex[:12], options)
            self._jobs[job.id] = job
            while len(self._jobs) > KEPT:
                self._jobs.popitem(last=False)
        threading.Thread(target=self._run, args=(job, function), daemon=True).start()
        return job

    def _run(self, job: Job, function: JobFunction) -> None:
        try:
            job.result = function(job)
            job.state = "succeeded"
        except ServiceError as error:
            job.error, job.state = error, "failed"
        except Exception as error:
            log.exception("the index job failed")
            job.error = ServiceError("internal", type(error).__name__)
            job.state = "failed"
        finally:
            job.finished = time.time()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def latest(self, repo: str | None = None) -> Job | None:
        """The job started last, of all or of one repository."""
        with self._lock:
            return next(
                (
                    job
                    for job in reversed(self._jobs.values())
                    if repo is None or job.options.get("repo") == repo
                ),
                None,
            )

    def wait(self, job_id: str, timeout: float = 10.0) -> Job | None:
        """Block until the job is over (for tests and scripts)."""
        deadline = time.monotonic() + timeout
        job = self.get(job_id)
        while job is not None and job.state == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        return job
