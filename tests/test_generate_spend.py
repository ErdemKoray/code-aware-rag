"""The daily and monthly spend limits, counted apart for asking and for evaluating (S20)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from coderag.config import Settings
from coderag.generate.base import Usage
from coderag.generate.log import AnswerLog, LogRecord
from coderag.generate.spend import SpendGuard, SpendLimitError, eval_guard, use_guard

NOW = datetime(2026, 3, 15, 12, 0, tzinfo=UTC)


def line(log: AnswerLog, time: str, paid: float, purpose: str | None = "use") -> None:
    """A line of the log with a time of our choice (`purpose` None: a line from before S20)."""
    extra = "" if purpose is None else f'"purpose": "{purpose}", '
    log.path.parent.mkdir(parents=True, exist_ok=True)
    with log.path.open("a", encoding="utf-8") as handle:
        handle.write(f'{{"time": "{time}", {extra}"paid_usd": {paid}}}\n')


def guard(log: AnswerLog, daily: float = 1.0, monthly: float = 10.0, purpose="use") -> SpendGuard:
    return SpendGuard(purpose, [log], daily, monthly, now=lambda: NOW)


def test_only_this_day_and_this_month_of_the_purpose_are_counted(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")
    line(log, "2026-03-15T00:00:00+00:00", 0.1)
    line(log, "2026-03-14T23:59:59+00:00", 0.2)  # this month, not today
    line(log, "2026-02-28T23:59:59+00:00", 0.4)  # last month
    line(log, "2025-03-15T12:00:00+00:00", 0.8)  # a year ago
    line(log, "2026-03-15T01:00:00+00:00", 1.6, "eval")
    line(log, "2026-03-15T02:00:00+00:00", 3.2, None)  # written before there were purposes

    used = guard(log).spent()
    measured = guard(log, purpose="eval").spent()

    assert (used.today_usd, used.month_usd) == pytest.approx((0.1, 0.3))
    assert (measured.today_usd, measured.month_usd) == pytest.approx((1.6, 1.6))


def test_the_day_is_the_utc_day_whatever_the_clock_says(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")
    line(log, "2026-03-14T22:00:00+00:00", 0.5)
    early = datetime(2026, 3, 15, 1, 0, tzinfo=timezone(timedelta(hours=3)))  # 22:00 UTC, the 14th

    spent = SpendGuard("use", [log], 1.0, 10.0, now=lambda: early).spent()

    assert spent.today_usd == 0.5


def test_the_log_stamps_its_purpose_on_every_line(tmp_path):
    record = LogRecord("m", "v", "q", "ANSWERED", False, Usage(), 0.5, 0.5, 0, 0, 0.0)
    AnswerLog(tmp_path / "log.jsonl").append(record)
    AnswerLog(tmp_path / "log.jsonl", "eval").append(record)

    log = AnswerLog(tmp_path / "log.jsonl")

    assert [r["purpose"] for r in log.records()] == ["use", "eval"]
    assert log.spent_usd() == 1.0 and log.spent_usd(purpose="eval") == 0.5


@pytest.mark.parametrize(
    ("time", "daily", "monthly", "setting"),
    [
        ("2026-03-15T09:00:00+00:00", 1.0, 10.0, "ANSWER_DAILY_LIMIT_USD"),
        ("2026-03-01T09:00:00+00:00", 5.0, 1.0, "ANSWER_MONTHLY_LIMIT_USD"),
    ],
)
def test_a_call_that_could_pass_either_limit_is_refused(tmp_path, time, daily, monthly, setting):
    log = AnswerLog(tmp_path / "log.jsonl")
    line(log, time, 0.9)

    with guard(log, daily, monthly).reserve(0.1):  # exactly the limit is allowed
        pass
    with pytest.raises(SpendLimitError, match=setting):
        with guard(log, daily, monthly).reserve(0.11):
            pytest.fail("the call must not be made")


def test_calls_still_running_count_until_they_are_over(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")
    first, second = guard(log), guard(log)  # one per request, as in the service

    with first.reserve(0.6):
        with pytest.raises(SpendLimitError, match="calls still running"):
            with second.reserve(0.6):
                pytest.fail("two requests must not pass the check together")
        with guard(log, purpose="eval").reserve(0.6):  # the other purpose has its own room
            pass
    with second.reserve(0.6):
        pass


def test_a_call_that_fails_gives_its_room_back(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")

    with pytest.raises(RuntimeError):
        with guard(log).reserve(0.9):
            raise RuntimeError("the call failed")
    with guard(log).reserve(0.9):
        pass


def test_a_limit_of_zero_spends_nothing(tmp_path):
    with pytest.raises(SpendLimitError):
        with guard(AnswerLog(tmp_path / "log.jsonl"), daily=0.0).reserve(0.000001):
            pytest.fail("nothing may be spent")


def test_the_settings_give_each_purpose_its_limits_and_both_logs(tmp_path):
    settings = Settings(
        _env_file=None,
        answer_log_path=tmp_path / "answers.jsonl",
        judge_log_path=tmp_path / "judge.jsonl",
        answer_daily_limit_usd=1,
        answer_monthly_limit_usd=2,
        eval_daily_limit_usd=3,
        eval_monthly_limit_usd=4,
    )
    record = LogRecord("m", "v", "q", "JUDGED", False, Usage(), 0.5, 0.5, 0, 0, 0.0)
    AnswerLog(settings.answer_log_path, "eval").append(record)
    AnswerLog(settings.judge_log_path, "eval").append(record)

    used, measured = use_guard(settings), eval_guard(settings)

    assert (used.daily_usd, used.monthly_usd, used.spent().today_usd) == (1, 2, 0)
    assert (measured.daily_usd, measured.monthly_usd, measured.spent().today_usd) == (3, 4, 1.0)
