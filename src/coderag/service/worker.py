"""The worker process (S22): a skeleton until the job queue of S24.

It runs next to the API, says whether it can reach what it will work with (the database and the
Qdrant server) and waits. It does not open a local Qdrant folder: only one process may, and that
is the API's.
"""

import logging
import threading
from dataclasses import dataclass

from sqlalchemy import text

from coderag.config import Settings
from coderag.db import engine_for
from coderag.index.store import connect

logger = logging.getLogger(__name__)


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


def run(settings: Settings, stop: threading.Event, interval: float = 30.0) -> None:
    """Wait for `stop`, saying when what the worker needs comes and goes."""
    logger.info("worker started")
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
    logger.info("worker stopped")
