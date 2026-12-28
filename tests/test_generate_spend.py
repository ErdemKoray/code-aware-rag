"""The daily and monthly spend limits, counted apart for asking and for evaluating (S20), held in
the database (S22)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from ledger_helpers import add_paid, ledger_of, settings_of, spend_rows

from coderag.generate.base import Usage
from coderag.generate.ledger import LedgerError
from coderag.generate.log import LogRecord
from coderag.generate.spend import SpendGuard, SpendLimitError, eval_guard, use_guard, windows

NOW = datetime(2026, 3, 15, 12, 0, tzinfo=UTC)


def guard(tmp_path, daily: float = 1.0, monthly: float = 10.0, purpose="use") -> SpendGuard:
    return SpendGuard(purpose, ledger_of(tmp_path), daily, monthly, now=lambda: NOW)


def line(tmp_path, time: str, paid: float, purpose: str | None = "use") -> None:
    add_paid(settings_of(tmp_path), time, paid, purpose)


def test_only_this_day_and_this_month_of_the_purpose_are_counted(tmp_path):
    line(tmp_path, "2026-03-15T00:00:00+00:00", 0.1)
    line(tmp_path, "2026-03-14T23:59:59+00:00", 0.2)  # this month, not today
    line(tmp_path, "2026-02-28T23:59:59+00:00", 0.4)  # last month
    line(tmp_path, "2025-03-15T12:00:00+00:00", 0.8)  # a year ago
    line(tmp_path, "2026-03-15T01:00:00+00:00", 1.6, "eval")
    line(tmp_path, "2026-03-15T02:00:00+00:00", 3.2, None)  # written before there were purposes

    used = guard(tmp_path).spent()
    measured = guard(tmp_path, purpose="eval").spent()

    assert (used.today_usd, used.month_usd) == pytest.approx((0.1, 0.3))
    assert (measured.today_usd, measured.month_usd) == pytest.approx((1.6, 1.6))


def test_the_day_is_the_utc_day_whatever_the_clock_says(tmp_path):
    line(tmp_path, "2026-03-14T22:00:00+00:00", 0.5)
    early = datetime(2026, 3, 15, 1, 0, tzinfo=timezone(timedelta(hours=3)))  # 22:00 UTC, the 14th

    spent = SpendGuard("use", ledger_of(tmp_path), 1.0, 10.0, now=lambda: early).spent()

    assert spent.today_usd == 0.5


def test_december_ends_with_the_year():
    day, month = windows(datetime(2026, 12, 31, 23, 59, tzinfo=UTC))

    assert day[1] == month[1] == datetime(2027, 1, 1, tzinfo=UTC)
    assert month[0] == datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("time", "daily", "monthly", "setting"),
    [
        ("2026-03-15T09:00:00+00:00", 1.0, 10.0, "ANSWER_DAILY_LIMIT_USD"),
        ("2026-03-01T09:00:00+00:00", 5.0, 1.0, "ANSWER_MONTHLY_LIMIT_USD"),
    ],
)
def test_a_call_that_could_pass_either_limit_is_refused(tmp_path, time, daily, monthly, setting):
    line(tmp_path, time, 0.9)

    with guard(tmp_path, daily, monthly).reserve(0.1):  # exactly the limit is allowed
        pass
    with pytest.raises(SpendLimitError, match=setting):
        with guard(tmp_path, daily, monthly).reserve(0.11):
            pytest.fail("the call must not be made")

    assert [r["state"] for r in spend_rows(settings_of(tmp_path))] == ["paid"]


def test_calls_still_running_count_until_they_are_over(tmp_path):
    first, second = guard(tmp_path), guard(tmp_path)  # one per request, as in the service

    with first.reserve(0.6):
        with pytest.raises(SpendLimitError, match="calls still running"):
            with second.reserve(0.6):
                pytest.fail("two requests must not pass the check together")
        with guard(tmp_path, purpose="eval").reserve(0.6):  # the other purpose has its own room
            pass
        assert first.spent().today_usd == 0.0  # reserved is not paid
    with second.reserve(0.6):
        pass


def test_a_call_that_fails_gives_its_room_back(tmp_path):
    with pytest.raises(RuntimeError):
        with guard(tmp_path).reserve(0.9):
            raise RuntimeError("the call failed")
    with guard(tmp_path).reserve(0.9):
        pass


def test_a_reservation_stays_when_the_ledger_failed_during_the_call(tmp_path):
    with pytest.raises(LedgerError):
        with guard(tmp_path).reserve(0.9):
            raise LedgerError("what was paid could not be written")

    with pytest.raises(SpendLimitError, match="calls still running"):
        with guard(tmp_path).reserve(0.2):
            pytest.fail("the money of the lost call may have been spent")


def test_a_limit_of_zero_spends_nothing(tmp_path):
    with pytest.raises(SpendLimitError):
        with guard(tmp_path, daily=0.0).reserve(0.000001):
            pytest.fail("nothing may be spent")


def test_the_settings_give_each_purpose_its_limits_and_one_ledger(tmp_path):
    settings = settings_of(
        tmp_path,
        answer_daily_limit_usd=1,
        answer_monthly_limit_usd=2,
        eval_daily_limit_usd=3,
        eval_monthly_limit_usd=4,
    )
    record = LogRecord("m", "v", "JUDGED", False, Usage(), 0.5, 0.5, 0, 0, 0.0)
    ledger_of(tmp_path).log("eval").append(record)
    ledger_of(tmp_path).log("eval").append(record)

    used, measured = use_guard(settings), eval_guard(settings)

    assert (used.daily_usd, used.monthly_usd, used.spent().today_usd) == (1, 2, 0)
    assert (measured.daily_usd, measured.monthly_usd, measured.spent().today_usd) == (3, 4, 1.0)
