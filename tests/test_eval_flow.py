"""The cross-stack evaluation of sprint 32: its questions and its money."""

import hashlib
from datetime import UTC, datetime

import pytest

from coderag.config import Settings
from coderag.eval.cross_stack import GOLDEN, REPOS, load_cross
from coderag.eval.flow_run import (
    SONNET,
    STAGE_1,
    Paid,
    load_split,
    main,
    may_spend,
    once,
    shown,
    status_of,
)
from coderag.eval.retell import SYSTEM, asked, retell, written
from coderag.eval.tracer_run import chosen, load_subset
from coderag.generate.base import GenerationError, Usage
from coderag.generate.ledger import Ledger
from coderag.generate.log import LogRecord
from coderag.tracer.fake import ScriptedTurns
from coderag.tracer.files import RepoFiles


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


# --- the second telling, and what the judge sees --------------------------------------------------

LINK = {"layer": "data", "path": "a.sql", "start_line": 2, "end_line": 3, "explanation": "Old."}
TRACE = {
    "links": [LINK, LINK | {"start_line": 5, "end_line": 5, "rules": "Old rule."}],
    "missing": [{"layer": "service", "what": "the job"}],
}


@pytest.fixture
def files(tmp_path) -> RepoFiles:
    text = "".join(f"-- row {n}\n" for n in range(1, 10)) + "x" * 500 + "\n"
    (tmp_path / "a.sql").write_bytes(text.encode())
    return RepoFiles(tmp_path, {"a.sql": hashlib.sha256(text.encode()).hexdigest()})


def test_a_chain_is_told_again_from_its_lines_alone(files) -> None:
    given = {"links": [{"number": 1, "explanation": "New.", "rules": "Both."}], "summary": "So."}
    model = ScriptedTurns([("tell", given)], model=SONNET)
    made = retell("Where?", TRACE, files, model)

    (request,) = model.requests
    sent = request.messages[0]["content"][0]["text"]
    assert sent == asked("Where?", TRACE["links"], files)
    assert "## Link 1: data, a.sql\n2| -- row 2\n3| -- row 3\n" in sent
    assert "Old" not in sent and "the job" not in sent and "row 4" not in sent
    assert request.system == SYSTEM and len(request.tools) == 1
    assert made.answer == (
        "So.\n\n1. **data**: New. Both. [a.sql:L2-3]\n2. **data**: Old. Old rule. [a.sql:L5-5]"
        "\n\nNot found:\n- service: the job"
    )
    assert (made.kept, made.dropped, made.uncited) == (1, 0, 0) and made.paid_usd > 0


def test_a_second_telling_cannot_add_a_link_or_a_citation() -> None:
    texts = [
        {"number": 1, "explanation": "It is in [b/c.py:L1-9] kept."},
        {"number": 2, "explanation": "Yes."},
        {"number": 7, "explanation": "More."},
    ]
    answer, kept, dropped, uncited = written(TRACE, {"links": texts, "summary": "See a.sql:L9."})

    assert "c.py" not in answer and "More" not in answer and "L9" not in answer
    assert (kept, dropped, uncited) == (0, 1, 2)


def test_a_reply_without_the_texts_is_an_error(files) -> None:
    with pytest.raises(GenerationError):
        retell("Where?", TRACE, files, ScriptedTurns("I would say so.", model=SONNET))


def test_the_judge_sees_what_any_answer_was_written_from(files) -> None:
    records = [
        {"context": [["a.sql", 1, 2]]},
        {"context": [], "seen": [["a.sql", 2, 4], ["a.sql", 10, 10]]},
    ]
    parts = shown(files, records)

    assert [(one.start_line, one.end_line) for one in parts] == [(1, 4), (10, 10)]
    assert parts[1].text == "x" * 400 + " ..."
    assert status_of({"links": []}) == "NOT_FOUND" and status_of({"links": [1]}) == "ANSWERED"
    assert status_of({"status": "NOT_FOUND"}) == "NOT_FOUND" and status_of({}) == "ANSWERED"
