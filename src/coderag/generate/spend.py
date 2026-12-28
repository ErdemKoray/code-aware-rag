"""How much may be spent on the model, per day and per month (S20).

Money is counted apart for its two purposes: `use` (`rag ask`, the API) and `eval` (the answers
and judgements of an evaluation), each with a daily and a monthly limit, so measuring never eats
what is left for asking. A day and a month are calendar ones in UTC, read from the time of each
line of the cost logs; lines written before there were purposes count for neither.

A call is allowed when what the window has already paid, plus what calls still running may cost,
plus its own worst case stays within both limits. The running calls are held in memory, so the
requests of one service cannot pass the check together; two processes at once still can.
"""

import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from coderag.config import Settings
from coderag.generate.base import GenerationError
from coderag.generate.log import AnswerLog, Purpose

_LOCK = threading.Lock()
_HELD: dict[Purpose, float] = {"use": 0.0, "eval": 0.0}  # worst cases of the calls still running


class SpendLimitError(GenerationError):
    """The call would take the money spent past a limit."""


@dataclass(frozen=True, slots=True)
class Spent:
    today_usd: float
    month_usd: float


def _now() -> datetime:
    return datetime.now(UTC)


class SpendGuard:
    def __init__(
        self,
        purpose: Purpose,
        logs: Sequence[AnswerLog],
        daily_usd: float,
        monthly_usd: float,
        *,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self.purpose: Purpose = purpose
        self.daily_usd = daily_usd
        self.monthly_usd = monthly_usd
        self._logs = tuple(logs)
        self._now = now

    def spent(self) -> Spent:
        """What the logs say has been paid for this purpose today and this month."""
        day = self._now().astimezone(UTC).date().isoformat()
        month = day[:7]
        return Spent(
            sum(log.spent_usd(since=day, purpose=self.purpose) for log in self._logs),
            sum(log.spent_usd(since=month, purpose=self.purpose) for log in self._logs),
        )

    @contextmanager
    def reserve(self, worst_usd: float) -> Iterator[None]:
        """Hold the worst case of a call while it runs; refuse it (`SpendLimitError`) when a
        limit could be passed. The call must be in the log before this block is left."""
        with _LOCK:
            self._check(worst_usd)
            _HELD[self.purpose] += worst_usd
        try:
            yield
        finally:
            with _LOCK:
                _HELD[self.purpose] = max(0.0, _HELD[self.purpose] - worst_usd)

    def _check(self, worst_usd: float) -> None:
        spent = self.spent()
        held = _HELD[self.purpose]
        prefix = "ANSWER" if self.purpose == "use" else "EVAL"
        for window, paid, limit, name in (
            ("today", spent.today_usd, self.daily_usd, f"{prefix}_DAILY_LIMIT_USD"),
            ("this month", spent.month_usd, self.monthly_usd, f"{prefix}_MONTHLY_LIMIT_USD"),
        ):
            if paid + held + worst_usd > limit:
                running = f", calls still running may cost ${held:.4f}" if held else ""
                raise SpendLimitError(
                    f"spent ${paid:.4f} {window} (UTC) on {self.purpose}{running} and this call "
                    f"may cost ${worst_usd:.4f}: that is past the limit of ${limit:.2f} ({name})"
                )


def _logs(settings: Settings) -> tuple[AnswerLog, AnswerLog]:
    return AnswerLog(settings.answer_log_path), AnswerLog(settings.judge_log_path)


def use_guard(settings: Settings) -> SpendGuard:
    """The limits of `rag ask` and the API."""
    return SpendGuard(
        "use",
        _logs(settings),
        settings.answer_daily_limit_usd,
        settings.answer_monthly_limit_usd,
    )


def eval_guard(settings: Settings) -> SpendGuard:
    """The limits of the evaluation's answers and judgements."""
    return SpendGuard(
        "eval",
        _logs(settings),
        settings.eval_daily_limit_usd,
        settings.eval_monthly_limit_usd,
    )
