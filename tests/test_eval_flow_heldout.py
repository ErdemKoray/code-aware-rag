"""The held-out measurement of sprint 32 may run once, with what is committed. No test reads the
held-out questions."""

from datetime import UTC, datetime

import pytest

from coderag.config import Settings
from coderag.eval import flow_heldout
from coderag.eval.cross_stack_run import save
from coderag.eval.flow_heldout import (
    ANSWER_ARMS,
    STAGE_2_USD,
    Refused,
    begin,
    left,
    main,
    measure,
    system_now,
)
from coderag.eval.flow_run import STAGE_1
from coderag.eval.tracer_run import chosen
from coderag.generate.base import GenerationError, Usage
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord

NOW = datetime(2027, 1, 2, tzinfo=UTC)


@pytest.fixture
def git(monkeypatch) -> dict[str, str]:
    """A repository in which nothing is changed; the tests change it."""
    state = {"status": "", "tree": "aaa"}

    def answer(*words: str) -> str:
        if words[0] == "status":
            return state["status"]
        return state["tree"] if ":" in words[1] else "c" * 40

    monkeypatch.setattr(flow_heldout, "git", answer)
    return state


def test_what_is_not_committed_is_not_measured(git) -> None:
    assert system_now(NOW).commit == "c" * 40
    git["status"] = " M src/coderag/tracer/prompt.py"
    with pytest.raises(Refused, match=r"not committed:\n M src/coderag/tracer/prompt\.py"):
        system_now(NOW)


def test_a_measurement_goes_on_with_its_own_system_and_never_begins_again(git, tmp_path) -> None:
    first = begin(tmp_path, NOW)
    assert begin(tmp_path, datetime(2027, 1, 3, tzinfo=UTC)) == first  # also its beginning

    git["tree"] = "bbb"
    with pytest.raises(Refused, match="began with the commit ccccccc"):
        begin(tmp_path, NOW)
    git["tree"] = "aaa"
    save(tmp_path / "judgements.json", [])
    with pytest.raises(Refused, match="measured once"):
        begin(tmp_path, NOW)


def test_the_stage_has_its_own_money(git, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'spend.sqlite').as_posix()}")
    system = system_now(datetime(2020, 1, 1, tzinfo=UTC))
    assert pytest.approx(2.00) == STAGE_2_USD + STAGE_1.sonnet + STAGE_1.rest
    assert left(system, 2.0) == STAGE_2_USD and left(system, 0.1) == 0.1

    Ledger.from_settings(Settings(_env_file=None)).log("eval").append(
        LogRecord("claude-haiku-5-5", "x", "TURN", False, Usage(), 0.8, 0.8, 0, 0, 1.0, None)
    )
    assert left(system, 2.0) == pytest.approx(0.07)


def test_what_is_recorded_is_not_done_again(monkeypatch, tmp_path) -> None:
    done: list[str] = []

    def work(name: str):
        def run(questions, *rest, **named) -> float:
            path = next(one for one in rest if hasattr(one, "name"))
            if path.stem == "tracer-bare" and "tracer-bare" not in done:
                done.append("tracer-bare")
                raise GenerationError("the line broke")
            done.append(path.stem)
            save(path, [{"embedded_tokens": 40}] if name == "run_trace" else [])
            if name == "run_trace":
                budgets.append(named["voyage_tokens"])
            return 0.01

        return run

    budgets: list[int] = []
    for name in ("run_contexts", "run_single", "run_trace", "run_judge"):
        monkeypatch.setattr(flow_heldout, name, work(name))
    with pytest.raises(GenerationError):
        measure(chosen(["o10"]), {}, tmp_path, lambda: 1.0, 100)
    assert done == ["contexts", *ANSWER_ARMS]
    assert measure(chosen(["o10"]), {}, tmp_path, lambda: 1.0, 100) == pytest.approx(0.02)
    assert done[5:] == ["tracer-bare", "judgements"]
    assert budgets == [100, 60]  # the searches share one limit


def test_only_seen_questions_are_rehearsed(capsys) -> None:
    assert main(["--rehearse", "o10", "t09", "--max-usd", "0"]) == 1
    assert "not among the seen questions: t09" in capsys.readouterr().err
    with pytest.raises(SystemExit):  # the held-out set is not measured by a slip of the hand
        main(["--max-usd", "0.87"])
