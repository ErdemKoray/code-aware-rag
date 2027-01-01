"""The ledger of what was spent, in the database (S22).

A row is money paid for a call, or money reserved for a call that is still running: the worst
case it may cost. Reserving reads the window and writes the reservation in one transaction that no
other writer can interleave with, so the API, the worker and the command line cannot pass a limit
together. A reservation whose call was lost with its process stays and counts, at its worst case,
in the day and the month it was made: the money may have been spent.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import Connection, Engine, delete, func, insert, select, text
from sqlalchemy.exc import SQLAlchemyError

from coderag.config import Settings
from coderag.db import engine_for
from coderag.db.tables import events, spend
from coderag.generate.base import GenerationError
from coderag.generate.log import LogRecord, Purpose

logger = logging.getLogger(__name__)

_POSTGRES_LOCK = "coderag.spend"
Window = tuple[datetime, datetime]  # from, up to but not including; both UTC


class LedgerError(GenerationError):
    """The database of the ledger cannot be used, so no money may be spent."""


def _sum(
    connection: Connection,
    purpose: Purpose | None,
    state: str,
    window: Window,
    model: str | None = None,
) -> float:
    query = select(func.coalesce(func.sum(spend.c.amount_usd), 0.0)).where(
        spend.c.state == state, spend.c.time >= window[0], spend.c.time < window[1]
    )
    if purpose is not None:
        query = query.where(spend.c.purpose == purpose)
    if model is not None:
        query = query.where(spend.c.model == model)
    return float(connection.scalar(query) or 0.0)


ALL_TIME: Window = (datetime(1, 1, 1, tzinfo=UTC), datetime(9999, 1, 1, tzinfo=UTC))


class Ledger:
    def __init__(self, open_engine: Callable[[], Engine]) -> None:
        self._open = open_engine

    @classmethod
    def from_settings(cls, settings: Settings) -> "Ledger":
        return cls(lambda: engine_for(settings))

    @contextmanager
    def _transaction(self) -> Iterator[Connection]:
        try:
            with self._open().begin() as connection:
                yield connection
        except SQLAlchemyError as error:  # the message of the driver may quote the server
            cause = getattr(error, "orig", None) or error
            raise LedgerError(
                f"the database of the spend ledger cannot be used ({type(cause).__name__}); "
                "check DATABASE_URL, and run `rag db upgrade` for a PostgreSQL database"
            ) from error

    def paid_usd(
        self,
        purpose: Purpose | None = None,
        window: Window = ALL_TIME,
        model: str | None = None,
    ) -> float:
        with self._transaction() as connection:
            return _sum(connection, purpose, "paid", window, model)

    def reserve(
        self,
        purpose: Purpose,
        amount_usd: float,
        now: datetime,
        day: Window,
        month: Window,
        check: Callable[[float, float, float, float], None],
    ) -> int:
        """Reserve an amount if `check(paid today, held today, paid this month, held this month)`
        does not raise; the id of the reservation."""
        with self._transaction() as connection:
            if connection.dialect.name == "postgresql":  # SQLite: BEGIN IMMEDIATE does it
                connection.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:name))"), {"name": _POSTGRES_LOCK}
                )
            check(
                _sum(connection, purpose, "paid", day),
                _sum(connection, purpose, "reserved", day),
                _sum(connection, purpose, "paid", month),
                _sum(connection, purpose, "reserved", month),
            )
            done = connection.execute(
                insert(spend).values(
                    time=now, purpose=purpose, state="reserved", amount_usd=amount_usd
                )
            )
            return int(done.inserted_primary_key[0])

    def release(self, reservation: int) -> None:
        with self._transaction() as connection:
            connection.execute(
                delete(spend).where(spend.c.id == reservation, spend.c.state == "reserved")
            )

    def log(self, purpose: Purpose = "use", event: str | None = None) -> "SpendLog":
        """Where the cost of calls of one purpose goes. With `event` (`answer`, `judge`) each
        call is recorded as an event too: an evaluation has no request that would record it."""
        return SpendLog(self, purpose, event)

    def _add(self, purpose: Purpose, event: str | None, record: LogRecord) -> None:
        now = datetime.now(UTC)
        with self._transaction() as connection:
            if record.paid_usd > 0:
                connection.execute(
                    insert(spend).values(
                        time=now,
                        purpose=purpose,
                        state="paid",
                        model=record.model,
                        amount_usd=record.paid_usd,
                    )
                )
            if event is not None:
                sent = None if record.from_cache else record.usage
                connection.execute(
                    insert(events).values(
                        time=now,
                        kind=event,
                        source=purpose,
                        status=record.status[:32],
                        not_found=record.status == "NOT_FOUND",
                        latency_ms=None if record.from_cache else round(record.seconds * 1000),
                        model=record.model,
                        prompt_version=record.prompt_version,
                        input_tokens=sent.input_tokens if sent else 0,
                        output_tokens=sent.output_tokens if sent else 0,
                        cache_write_tokens=sent.cache_write_tokens if sent else 0,
                        cache_read_tokens=sent.cache_read_tokens if sent else 0,
                        cost_usd=0.0 if record.from_cache else record.cost_usd,
                        paid_usd=record.paid_usd,
                        from_cache=record.from_cache,
                        citations=record.citations,
                        invalid_citations=record.invalid_citations,
                        request_id=record.request_id,
                    )
                )


class SpendLog:
    def __init__(self, ledger: Ledger, purpose: Purpose, event: str | None = None) -> None:
        self.ledger = ledger
        self.purpose: Purpose = purpose
        self.event = event

    def append(self, record: LogRecord) -> None:
        self.ledger._add(self.purpose, self.event, record)
