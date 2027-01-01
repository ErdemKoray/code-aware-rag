"""The cross-stack evaluation of sprint 32: its questions and its money."""

import hashlib
from datetime import UTC, datetime

import pytest

from coderag.config import Settings
from coderag.eval.cross_stack import GOLDEN, REPOS, load_cross
from coderag.eval.flow_run import SONNET, STAGE_1, Paid, load_split, main, may_spend, once
from coderag.eval.tracer_run import chosen, load_subset
from coderag.generate.base import GenerationError, Usage
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord


def test_the_control_questions_are_those_of_the_rule() -> None:
    split = load_split()
    seen = set(load_subset().questions)

    assert set(split["seen"]) == seen and set(split["tuning"]) <= seen
    assert not seen & set(split["control"])
    for repo in REPOS:
        new = [q.id for q in load_cross(GOLDEN) if q.repo == repo and q.id not in seen]
        new.sort(key=lambda one: hashlib.sha256(f"32:{one}".encode()).hexdigest())
        assert [q.id for q in chosen(split["control"]) if q.repo == repo] == new[:5]
    assert [q.repo for q in chosen(split["control"])] == list(REPOS) * 5


def test_a_command_never_spends_more_than_is_left_of_its_share() -> None:
    assert may_spend(Paid(0.0, 0.0), "claude-haiku-5-5", 0.1) == 0.1
    assert may_spend(Paid(0.0, 0.6), "claude-haiku-5-5", 0.1) == pytest.approx(0.03)
    assert may_spend(Paid(0.0, 0.7), "claude-haiku-5-5", 0.1) == 0.0
    # What one share has left does not help the other.
    assert may_spend(Paid(0.49, 0.0), SONNET, 0.1) == pytest.approx(0.01)
    assert STAGE_1.sonnet + STAGE_1.rest == pytest.approx(2.00 - 0.87)


def test_what_was_paid_is_known_for_each_model(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'spend.sqlite').as_posix()}")
    ledger = Ledger.from_settings(Settings(_env_file=None))
    for model, paid in ((SONNET, 0.2), ("claude-haiku-5-5", 0.01)):
        ledger.log("eval").append(
            LogRecord(model, "x", "TURN", False, Usage(), paid, paid, 0, 0, 1.0, None)
        )
    always = (datetime(2020, 1, 1, tzinfo=UTC), datetime(9999, 1, 1, tzinfo=UTC))

    assert ledger.paid_usd("eval", always, model=SONNET) == pytest.approx(0.2)
    assert ledger.paid_usd("eval", always) == pytest.approx(0.21)


def test_a_record_is_written_once_and_a_failure_is_said(tmp_path, capsys) -> None:
    def fails() -> float:
        raise GenerationError("no money")

    there = tmp_path / "there.json"
    there.write_text("[]", encoding="utf-8")
    assert once(there, fails) == 1 and "not written again" in capsys.readouterr().err
    assert once(tmp_path / "new.json", fails) == 1 and "no money" in capsys.readouterr().err
    (tmp_path / "control-single-chain.json").write_text("[]", encoding="utf-8")
    assert main(["--runs", str(tmp_path), "single", "control", "--max-usd", "0"]) == 1
