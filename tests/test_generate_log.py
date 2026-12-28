import json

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
