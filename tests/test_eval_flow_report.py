"""The report of sprint 32, from small records."""

import json

import pytest

from coderag.eval.cross_stack import GOLDEN, load_cross
from coderag.eval.flow_report import (
    chains_cited,
    error_of_mean,
    frozen,
    gained_lost,
    low_table,
    scores_of,
    sections,
    sides_of,
    sign_test,
    write_report,
    wrongly_complete,
)
from coderag.eval.judge import CRITERIA

QUESTIONS = [one for one in load_cross(GOLDEN) if one.id in ("t09", "o11", "b14")]
USAGE = {"output_tokens": 100}


def places(question, count: int | None = None) -> list[list]:
    """Blocks that hold every required place, or only so many of them."""
    return [[one.file, 1, 9_999] for one in question.required[:count]]


def single(question, count: int | None) -> dict:
    blocks = places(question, count)
    return {
        "id": question.id,
        "status": "ANSWERED",
        "answer": "It is so. " + " ".join(f"[{path}:L{a}-{b}]" for path, a, b in blocks),
        "stop_reason": "end_turn",
        "usage": USAGE,
        "cost_usd": 0.003,
        "seconds": 5.0,
        "context": places(question),
    }


def trace(question, count: int | None) -> dict:
    return {
        "id": question.id,
        "status": "complete",
        "answer": "It is so.",
        "ending": "finished",
        "links": [
            {"path": path, "start_line": a, "end_line": b} for path, a, b in places(question, count)
        ],
        "seen": places(question),
        "steps": [{"usage": USAGE, "calls": []}] * 3,
        "cost_usd": 0.006,
        "seconds": 20.0,
    }


def told(question) -> dict:
    usage = {"output_tokens": 50}
    return {"id": question.id, "answer": "Anew.", "usage": usage, "cost_usd": 0.02, "seconds": 9.0}


def write_records(runs, scores: dict[str, int], t3: int | None = None) -> None:
    runs.mkdir(exist_ok=True)
    records = {
        "single-chain": [single(q, 1) for q in QUESTIONS],
        "t2": [trace(q, None) for q in QUESTIONS],
        "t3": [trace(q, t3) for q in QUESTIONS],
        "retold-sonnet": [told(QUESTIONS[0])],
    }
    verdicts = [
        {
            "id": one["id"],
            "arm": arm,
            "repeat": repeat,
            "scores": {
                name: {"score": scores[arm] + (n if name == "correctness" else 0), "reason": "x"}
                for name in CRITERIA
            },
        }
        for arm, made in records.items()
        for n, one in enumerate(made)
        for repeat in (1, 2)
    ]
    for name, data in {**records, "judgements": verdicts}.items():
        (runs / f"control-{name}.json").write_text(json.dumps(data), encoding="utf-8")


SCORES = {"single-chain": 2, "t2": 3, "t3": 3, "retold-sonnet": 3}


def test_every_arm_is_measured_in_the_same_way(tmp_path) -> None:
    write_records(tmp_path, SCORES)
    made = sides_of(tmp_path, "control", list(SCORES))
    first = QUESTIONS[0].id

    assert not any(chains_cited(made["single-chain"]).values())
    assert all(chains_cited(made["t3"]).values())
    assert made["single-chain"][first].reached == made["t3"][first].reached
    # A chain told again has the links of the tracer and costs both.
    again = made["retold-sonnet"][first]
    assert again.links == made["t3"][first].links and again.words == 1
    assert again.cost_usd == pytest.approx(0.026) and again.seconds == 29.0
    assert again.requests == 4 and again.tokens == 350


def test_the_old_tracer_is_frozen_when_the_new_one_is_worse(tmp_path) -> None:
    def version(t3: int | None, score: int) -> str:
        write_records(tmp_path, SCORES | {"t3": score}, t3)
        return frozen(sides_of(tmp_path, "control", ["t2", "t3"]))[0]

    assert version(None, 3) == "t3"
    assert version(None, 2) == "t2"  # a correctness 1.00 lower
    assert version(1, 3) == "t2"  # three chains fewer


def test_a_chain_called_complete_without_a_required_file_is_counted(tmp_path) -> None:
    write_records(tmp_path, SCORES, t3=1)
    made = sides_of(tmp_path, "control", ["t2", "t3"])
    assert wrongly_complete(made["t2"]) == ([], 3)
    assert wrongly_complete(made["t3"]) == ([one.id for one in made_order(made)], 3)


def made_order(made) -> list:
    return [next(q for q in QUESTIONS if q.id == key) for key in made["t3"]]


def test_the_sign_test_has_the_numbers_of_the_rule() -> None:
    assert sign_test(5, 0) == pytest.approx(1 / 32) and sign_test(7, 1) == pytest.approx(9 / 256)
    assert sign_test(4, 0) > 0.05 and sign_test(6, 1) > 0.05 and sign_test(0, 0) == 1.0
    assert gained_lost({"a": False, "b": True, "c": True}, {"a": True, "b": False, "c": True}) == (
        1,
        1,
    )
    assert error_of_mean([1, 2, 3, 4, 5], 24) == pytest.approx(0.3227, abs=1e-4)


def test_a_low_answer_without_a_cause_is_not_hidden(tmp_path) -> None:
    write_records(tmp_path, SCORES)
    made = sides_of(tmp_path, "control", list(SCORES))
    (low,) = [key for key, score in scores_of(made["single-chain"]).items() if score <= 2]

    assert "not classified" in low_table(made, {})
    known = low_table(made, {f"single-chain/{low}": {"cause": "not said", "why": "The rule."}})
    assert "not classified" not in known and "The rule." in known


def test_the_sections_gain_two_chains_in_the_records_of_sprint_31() -> None:
    found = sections()
    assert found.passes and found.gained == ("o10", "o11") and found.lost == ()


def test_the_report_is_written_from_the_records(tmp_path) -> None:
    write_records(tmp_path / "runs", SCORES)
    output = tmp_path / "report.md"
    write_report(tmp_path / "runs", output, tmp_path / "none.md", tmp_path / "none.json")

    text = output.read_text(encoding="utf-8")
    assert "**Frozen tracer:** `t3`" in text and "go on to the held-out set" in text
    assert "`t3` told by Sonnet" in text and "told by Haiku" not in text
