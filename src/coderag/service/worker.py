"""The worker process (S24): takes index jobs from the queue and runs them, several at a time.

Each thread takes one job, with its own embedder and Qdrant client; the factory of the embedders
is where they are given one rate limiter to share. A repository has one job at a time, so no two
threads write the same index.

It needs a Qdrant server. A local Qdrant folder can be opened by one process only, and that is the
API's: then the API runs the jobs itself and the worker only says what it can reach and waits.

A stopped worker (Ctrl+C, a stopped container) gives its jobs back after the group in hand; one
that is killed leaves them to be taken again when their leases run out (`service.queue`).
"""

import logging
import socket
import threading
import uuid
from dataclasses import dataclass

from sqlalchemy import text

from coderag.config import Settings
from coderag.db import engine_for
from coderag.index.store import connect
from coderag.service.execute import ClientFactory, EmbedderFactory, run_job
from coderag.service.queue import HEARTBEAT_SECONDS, Job, Queue

logger = logging.getLogger(__name__)

POLL_SECONDS = 1.0  # how often an idle thread looks for a job


@dataclass(frozen=True, slots=True)
class Reach:
    database: bool
    qdrant: bool | None  # None: local mode, which the worker leaves alone

    @property
    def ok(self) -> bool:
        return self.database and self.qdrant is not False


def check(settings: Settings) -> Reach:
    database = True
    try:
        with engine_for(settings).connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as error:
        logger.debug("database: %s", type(error).__name__)
        database = False
    qdrant: bool | None = None
    if settings.qdrant_url:
        qdrant = True
        try:
            client = connect(settings)
            try:
                client.get_collections()
            finally:
                client.close()
        except Exception as error:
            logger.debug("qdrant: %s", type(error).__name__)
            qdrant = False
    return Reach(database, qdrant)


class Worker:
    def __init__(
        self,
        settings: Settings,
        embedder_factory: EmbedderFactory,
        *,
        queue: Queue | None = None,
        client_factory: ClientFactory = connect,
        concurrency: int | None = None,
        poll_seconds: float = POLL_SECONDS,
        heartbeat_seconds: float = HEARTBEAT_SECONDS,
    ) -> None:
        self.settings = settings
        self._embedder_factory = embedder_factory
        self._queue = queue
        self._client_factory = client_factory
        self.concurrency = concurrency or settings.worker_concurrency
        self._poll = poll_seconds
        self._heartbeat = heartbeat_seconds
        self.name = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"

    @property
    def queue(self) -> Queue:
        if self._queue is None:  # made on first use: the database may not be there at the start
            self._queue = Queue.from_settings(self.settings)
        return self._queue

    def run_one(self, holder: str | None = None, stop: threading.Event | None = None) -> Job | None:
        """Take one job and run it to its end; None when none is waiting."""
        job = self.queue.claim("worker", holder or self.name)
        if job is None:
            return None
        run_job(
            self.queue,
            job,
            self.settings,
            embedder_factory=self._embedder_factory,
            client_factory=self._client_factory,
            stop=stop,
            heartbeat=self._heartbeat,
        )
        return self.queue.get(job.id)

    def _loop(self, holder: str, stop: threading.Event) -> None:
        failing = False
        while not stop.is_set():
            try:
                taken = self.run_one(holder, stop)
                failing = False
            except Exception as error:  # the database is away: say it once and look again
                if not failing:
                    logger.warning("cannot take or end a job (%s)", type(error).__name__)
                failing, taken = True, None
            if taken is None:
                stop.wait(self._poll)

    def run(self, stop: threading.Event) -> None:
        """Run jobs, `concurrency` at a time, until `stop` is set."""
        threads = [
            threading.Thread(target=self._loop, args=(f"{self.name}-{number}", stop), daemon=True)
            for number in range(1, self.concurrency + 1)
        ]
        for thread in threads:
            thread.start()
        while not stop.wait(self._poll):
            pass
        for thread in threads:
            thread.join()


def wait(settings: Settings, stop: threading.Event, interval: float = 30.0) -> None:
    """Wait for `stop`, saying when what the worker needs comes and goes (local mode)."""
    last: Reach | None = None
    while not stop.is_set():
        reach = check(settings)
        if reach != last:
            fields = {"database": reach.database, "qdrant": reach.qdrant}
            logger.log(
                logging.INFO if reach.ok else logging.WARNING,
                "worker ready" if reach.ok else "worker waiting",
                extra={"fields": fields},
            )
            last = reach
        stop.wait(interval)


def run(
    settings: Settings,
    stop: threading.Event,
    embedder_factory: EmbedderFactory,
    interval: float = 30.0,
) -> None:
    logger.info("worker started")
    if settings.qdrant_url is None:
        logger.warning(
            "no QDRANT_URL: the index is a local folder only the API can open, so the API runs "
            "the index jobs itself and this worker takes none"
        )
        wait(settings, stop, interval)
    else:
        worker = Worker(settings, embedder_factory)
        logger.info("taking jobs", extra={"fields": {"at_a_time": worker.concurrency}})
        worker.run(stop)
    logger.info("worker stopped")
