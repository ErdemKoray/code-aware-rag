"""What a call cost, in the ledger (S22), and the old cost logs taken into the database."""

import json
import threading
from datetime import UTC, datetime

import pytest
from ledger_helpers import event_rows, ledger_of, settings_of, spend_rows
from pydantic import SecretStr

from coderag.db import database_url, engine_for, prepare
from coderag.db.legacy import import_logs
from coderag.generate.base import Usage
from coderag.generate.ledger import Ledger, LedgerError
from coderag.generate.log import LogRecord


def record(paid: float, cached: bool = False) -> LogRecord:
    return LogRecord(
        model="m",
        prompt_version="v1",
        status="ANSWERED",
        from_cache=cached,
        usage=Usage(1, 2, 3, 4),
        cost_usd=0.5,
        paid_usd=paid,
        citations=3,
        invalid_citations=1,
        seconds=1.5,
    )


def test_what_a_call_paid_is_a_row_of_its_purpose(tmp_path):
    ledger = ledger_of(tmp_path)

    ledger.log().append(record(0.25))
    ledger.log("eval").append(record(0.5))
    ledger.log().append(record(0.0, cached=True))

    assert [(r["purpose"], r["amount_usd"]) for r in spend_rows(settings_of(tmp_path))] == [
        ("use", 0.25),
        ("eval", 0.5),
    ]
    assert ledger.paid_usd("use") == 0.25 and ledger.paid_usd() == 0.75
    assert event_rows(settings_of(tmp_path)) == []  # the request records its own event


def test_a_log_of_an_evaluation_records_an_event_of_each_call(tmp_path):
    log = ledger_of(tmp_path).log("eval", event="judge")

    log.append(record(0.25))
    log.append(record(0.0, cached=True))

    paid, cached = event_rows(settings_of(tmp_path))
    assert (paid["kind"], paid["source"], paid["status"]) == ("judge", "eval", "ANSWERED")
    assert (paid["input_tokens"], paid["output_tokens"], paid["latency_ms"]) == (1, 2, 1500)
    assert (paid["cost_usd"], paid["paid_usd"], paid["invalid_citations"]) == (0.5, 0.25, 1)
    assert (cached["from_cache"], cached["input_tokens"], cached["cost_usd"]) == (True, 0, 0.0)


def test_threads_writing_at_once_lose_no_row(tmp_path):
    ledger = ledger_of(tmp_path)

    def write() -> None:
        for _ in range(20):
            ledger.log().append(record(0.01))

    threads = [threading.Thread(target=write) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(spend_rows(settings_of(tmp_path))) == 120
    assert ledger.paid_usd() == pytest.approx(1.2)


def test_a_database_that_cannot_be_reached_is_a_ledger_error_without_the_password(tmp_path):
    settings = settings_of(tmp_path)
    settings.database_url = SecretStr("postgresql://rag:secret-password@127.0.0.1:1/nothing")

    with pytest.raises(LedgerError, match="DATABASE_URL") as failure:
        Ledger.from_settings(settings).paid_usd()

    assert "secret-password" not in str(failure.value)


def test_a_postgres_url_uses_the_driver_the_project_installs(tmp_path):
    settings = settings_of(tmp_path)
    for short in ("postgresql://u@h/db", "postgres://u@h/db", "postgresql+psycopg://u@h/db"):
        settings.database_url = SecretStr(short)
        assert database_url(settings) == "postgresql+psycopg://u@h/db"


# --- the cost logs of before --------------------------------------------------------------------


def old_line(**changes) -> dict:
    line = {
        "time": "2026-03-15T09:00:00+00:00",
        "purpose": "use",
        "model": "claude-haiku-5-5",
        "prompt_version": "v2",
        "question": "a question nobody must see in the database",
        "status": "ANSWERED",
        "from_cache": False,
        "usage": {"input_tokens": 10, "output_tokens": 20},
        "cost_usd": 0.002,
        "paid_usd": 0.002,
        "citations": 4,
        "invalid_citations": 0,
        "seconds": 2.0,
    }
    return {**line, **changes}


def write_log(path, *lines) -> None:
    path.write_bytes(
        b"".join(
            (line if isinstance(line, bytes) else json.dumps(line).encode()) + b"\n"
            for line in lines
        )
    )


def old_logs(tmp_path):
    answers, judge = tmp_path / "answer_log.jsonl", tmp_path / "judge_log.jsonl"
    no_purpose = old_line(paid_usd=0.5, time="2026-03-14T09:00:00+00:00")
    del no_purpose["purpose"]
    cached = old_line(from_cache=True, paid_usd=0.0)
    write_log(answers, old_line(), no_purpose, cached, cached, b'{"time": "2026', b"[1]")
    write_log(judge, old_line(purpose="eval", status="JUDGED", paid_usd=0.001))
    return answers, judge


def test_the_old_logs_are_taken_in_once_and_without_their_questions(tmp_path, caplog):
    answers, judge = old_logs(tmp_path)
    settings = settings_of(tmp_path, answer_log_path=answers, judge_log_path=judge)
    engine = engine_for(settings)  # a new SQLite database takes them in by itself

    again = import_logs(engine, answers, judge)

    rows = event_rows(settings)
    assert (again.lines, again.added) == (5, 0)
    assert [r["kind"] for r in rows] == ["answer"] * 4 + ["judge"]
    assert {r["source"] for r in rows} == {"import"}
    assert "nobody must see" not in json.dumps(rows, default=str)
    assert [(r["purpose"], r["amount_usd"]) for r in spend_rows(settings)] == [
        ("use", 0.002),
        (None, 0.5),
        ("eval", 0.001),
    ]
    assert "cannot be read" in caplog.text
    assert answers.read_bytes().count(b"\n") == 6  # the files are left as they are


def test_upgrade_takes_in_what_was_written_since(tmp_path):
    answers, judge = old_logs(tmp_path)
    settings = settings_of(tmp_path, answer_log_path=answers, judge_log_path=judge)
    engine_for(settings)
    with answers.open("ab") as handle:
        handle.write(json.dumps(old_line(paid_usd=0.25)).encode() + b"\n")

    imported = prepare(settings)

    assert (imported.added, imported.paid_usd) == (1, 0.25)
    today = (datetime(2026, 3, 15, tzinfo=UTC), datetime(2026, 3, 16, tzinfo=UTC))
    assert ledger_of(tmp_path).paid_usd("use", today) == pytest.approx(0.252)
