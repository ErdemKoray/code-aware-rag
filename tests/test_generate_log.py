import json
import threading

import pytest

from coderag.generate.base import Usage
from coderag.generate.log import AnswerLog, LogRecord


def record(paid: float, cached: bool = False) -> LogRecord:
    return LogRecord(
        model="m",
        prompt_version="v1",
        question="Why é?",
        status="ANSWERED",
        from_cache=cached,
        usage=Usage(1, 2, 3, 4),
        cost_usd=0.5,
        paid_usd=paid,
        citations=3,
        invalid_citations=1,
        seconds=1.0,
    )


def test_every_answer_is_a_line_with_its_tokens_and_cost(tmp_path):
    log = AnswerLog(tmp_path / "deep" / "log.jsonl")

    log.append(record(0.25))

    (line,) = (tmp_path / "deep" / "log.jsonl").read_text(encoding="utf-8").splitlines()
    data = json.loads(line)
    assert data["usage"] == {
        "input_tokens": 1,
        "output_tokens": 2,
        "cache_write_tokens": 3,
        "cache_read_tokens": 4,
    }
    assert (data["paid_usd"], data["cost_usd"], data["invalid_citations"]) == (0.25, 0.5, 1)
    assert data["question"] == "Why é?" and "time" in data


def test_what_was_spent_is_the_sum_of_what_each_run_paid():
    log = AnswerLog("data/out/not-written.jsonl")

    assert log.spent_usd() == 0.0 and log.records() == []


def test_a_cached_answer_adds_nothing_to_the_spend(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")

    log.append(record(0.25))
    log.append(record(0.0, cached=True))
    log.append(record(0.5))

    assert log.spent_usd() == 0.75 and len(log.records()) == 3


def test_threads_writing_at_once_lose_no_line(tmp_path):
    log = AnswerLog(tmp_path / "log.jsonl")

    def write() -> None:
        for _ in range(100):
            log.append(record(0.01))

    threads = [threading.Thread(target=write) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(log.records()) == 800 and log.spent_usd() == pytest.approx(8.0)


@pytest.mark.parametrize("torn", [b'{"time": "2026', b'{"question": "\xc3', b"[1]\n"])
def test_a_line_that_cannot_be_read_is_skipped_and_does_not_take_the_next(tmp_path, torn, caplog):
    log = AnswerLog(tmp_path / "log.jsonl")
    log.append(record(0.25))
    with log.path.open("ab") as handle:
        handle.write(torn)

    log.append(record(0.5))

    assert log.spent_usd() == 0.75 and len(log.records()) == 2
    assert "cannot be read" in caplog.text
