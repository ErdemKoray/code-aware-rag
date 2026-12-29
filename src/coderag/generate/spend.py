"""How much may be spent on the model, per day and per month (S20; the database since S22).

Money is counted apart for its two purposes: `use` (`rag ask`, the API) and `eval` (the answers
and judgements of an evaluation), each with a daily and a monthly limit, so measuring never eats
what is left for asking. A day and a month are calendar ones in UTC. Lines of the old logs that
were written before there were purposes count for neither.

A call is allowed when what the window has already paid, plus what calls still running may cost,
plus its own worst case stays within both limits. The running calls are reservations in the
ledger (`generate.ledger`), so no two requests or processes can pass the check together.
"""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from coderag.config import Settings
from coderag.generate.base import GenerationError
from coderag.generate.ledger import Ledger, LedgerError, Window
from coderag.generate.log import Purpose

logger = logging.getLogger(__name__)


class SpendLimitError(GenerationError):
    """The call would take the money spent past a limit."""


@dataclass(frozen=True, slots=True)
class Spent:
    today_usd: float
    month_usd: float


def _now() -> datetime:
    return datetime.now(UTC)


def windows(now: datetime) -> tuple[Window, Window]:
    """The UTC day and the UTC month `now` is in."""
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    next_month = (month + timedelta(days=32)).replace(day=1)
    return (day, day + timedelta(days=1)), (month, next_month)


class SpendGuard:
    def __init__(
        self,
        purpose: Purpose,
        ledger: Ledger,
        daily_usd: float,
        monthly_usd: float,
        *,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self.purpose: Purpose = purpose
        self.daily_usd = daily_usd
        self.monthly_usd = monthly_usd
        self._ledger = ledger
        self._now = now

    def spent(self) -> Spent:
        """What the ledger says has been paid for this purpose today and this month."""
        day, month = windows(self._now())
        return Spent(
            self._ledger.paid_usd(self.purpose, day), self._ledger.paid_usd(self.purpose, month)
        )

    @contextmanager
    def reserve(self, worst_usd: float) -> Iterator[None]:
        """Hold the worst case of a call while it runs; refuse it (`SpendLimitError`) when a
        limit could be passed. The call must be in the ledger before this block is left.

        When the ledger itself fails inside the block, the reservation stays: what was paid may
        not have been written."""
        now = self._now().astimezone(UTC)
        day, month = windows(now)

        def check(paid_today: float, held_today: float, paid: float, held: float) -> None:
            self._check(worst_usd, paid_today, held_today, "today", "DAILY", self.daily_usd)
            self._check(worst_usd, paid, held, "this month", "MONTHLY", self.monthly_usd)

        reservation = self._ledger.reserve(self.purpose, worst_usd, now, day, month, check)
        try:
            yield
        except LedgerError:
            raise
        except BaseException:
            self._release(reservation)
            raise
        else:
            self._release(reservation)

    def _release(self, reservation: int) -> None:
        try:
            self._ledger.release(reservation)
        except LedgerError:  # it stays and counts: the safe side
            logger.warning("a spend reservation could not be released", exc_info=True)

    def _check(
        self,
        worst_usd: float,
        paid: float,
        held: float,
        window: str,
        setting: str,
        limit: float,
    ) -> None:
        if paid + held + worst_usd > limit:
            prefix = "ANSWER" if self.purpose == "use" else "EVAL"
            running = f", calls still running may cost ${held:.4f}" if held else ""
            raise SpendLimitError(
                f"spent ${paid:.4f} {window} (UTC) on {self.purpose}{running} and this call "
                f"may cost ${worst_usd:.4f}: that is past the limit of ${limit:.2f} "
                f"({prefix}_{setting}_LIMIT_USD)"
            )


def use_guard(settings: Settings) -> SpendGuard:
    """The limits of `rag ask` and the API."""
    return SpendGuard(
        "use",
        Ledger.from_settings(settings),
        settings.answer_daily_limit_usd,
        settings.answer_monthly_limit_usd,
    )


def eval_guard(settings: Settings) -> SpendGuard:
    """The limits of the evaluation's answers and judgements."""
    return SpendGuard(
        "eval",
        Ledger.from_settings(settings),
        settings.eval_daily_limit_usd,
        settings.eval_monthly_limit_usd,
    )
