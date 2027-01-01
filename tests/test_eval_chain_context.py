"""The rule of sprint 30 for the chain in the context, on records made up here."""

import pytest

from coderag.config import Settings
from coderag.eval.chain_context import (
    BASELINE,
    BOUND,
    RECORDS,
    REPORT,
    checks,
    compared,
    main,
    passes,
    render,
    sign_test,
    winner,
)
from coderag.eval.cross_stack import Layer
from coderag.eval.cross_stack_report import load_contexts
from coderag.eval.cross_stack_run import ArmRecord, ContextRecord, PlaceFound
from coderag.eval.front_links import TODAY

NAMES = load_contexts(BASELINE)


def with_full(extra: int, lost: int = 0, files: int = 20) -> list[ContextRecord]:
    """The baseline with the first `extra` questions made whole, the first `lost` of the whole ones
    broken, and `files` more required places found anywhere."""
    made = []
    for record in NAMES:
        places = record.arms[TODAY].required
        if all(place.in_file for place in places):
            if lost > 0:
                lost -= 1
                places = (PlaceFound(places[0].layer, places[0].file, False, False), *places[1:])
        elif extra > 0:
            extra -= 1
            places = tuple(PlaceFound(p.layer, p.file, True, True) for p in places)
        elif files > 0 and sum(not p.in_file for p in places) > 1:
            files -= 1
            first = next(n for n, p in enumerate(places) if not p.in_file)
            found = PlaceFound(places[first].layer, places[first].file, True, True)
            places = (*places[:first], found, *places[first + 1 :])
        made.append(
            ContextRecord(
                record.id, record.repo, record.flow, {TODAY: ArmRecord(1, places, (), ())}
            )
        )
    return made


def test_the_sign_test_has_the_values_the_rule_was_written_with():
    found = {(g, n): round(sign_test(g, n), 4) for g, n in [(6, 0), (7, 1), (8, 1), (9, 1)]}
    assert found == {(6, 0): 0.0156, (7, 1): 0.0352, (8, 1): 0.0195, (9, 1): 0.0107}
    assert sign_test(0, 0) == 1
    assert round(BOUND, 4) == 0.0167


def test_the_baseline_has_the_numbers_of_the_rule():
    found = {check.name: (check.needed, check.found) for check in checks(NAMES, NAMES)}
    assert found["1a. full chains"] == (16, 10)
    assert found["2. connected chains"] == (24, 20)
    assert found["3. required files"] == (175, 169)
    assert found["4. required places by lines"] == (148, 148)
    assert [found[f"5. {layer.value}, files"][1] for layer in Layer] == [90, 32, 34, 33]
    assert [found[f"5. {layer.value}, by lines"][1] for layer in Layer] == [75, 31, 28, 28]
    assert not passes(NAMES, NAMES)


@pytest.mark.parametrize(
    ("gained", "lost", "holds"),
    [(5, 0, False), (6, 0, True), (7, 1, False), (8, 1, False), (9, 1, True)],
)
def test_both_parts_of_the_first_condition_are_needed(gained, lost, holds):
    arm = with_full(gained, lost)
    assert [len(found) for found in compared(NAMES, arm)] == [gained, lost]
    assert passes(NAMES, arm) is holds


def test_a_layer_that_loses_two_places_stops_an_arm():
    arm = with_full(8)
    assert passes(NAMES, arm)
    gone = 0
    for number, record in enumerate(arm):
        places = list(record.arms[TODAY].required)
        for place, one in enumerate(places):
            if one.layer == "ui" and one.in_file and record.id not in ("t04",) and gone < 30:
                if not all(p.in_file for p in places):
                    places[place] = PlaceFound(one.layer, one.file, False, False)
                    gone += 1
        arm[number] = ContextRecord(
            record.id, record.repo, record.flow, {TODAY: ArmRecord(1, tuple(places), (), ())}
        )
    missed = {check.name for check in checks(NAMES, arm) if not check.holds}
    assert "5. ui, files" in missed
    assert not passes(NAMES, arm)


def test_the_control_cannot_be_chosen():
    good = with_full(8)
    assert winner(NAMES, {"control": good}) == "names"
    assert winner(NAMES, {"round-1": NAMES, "round-2": good}) == "chain"
    text = render(NAMES, {"round-1": NAMES, "control": good})
    assert "The rule gives `CONTEXT_LINKS=names`" in text
    assert "+8 −0, p = 0.0039" in text and "**+0 −0, p = 1.00000**" in text
    assert "`round-1` against the control: full chains gained none; lost " in text


def test_a_round_is_measured_once(tmp_path, capsys):
    (tmp_path / "round-1.json").write_text("[]", encoding="utf-8")
    assert main(["--records", str(tmp_path), "run", "round-1"]) == 1
    assert "has been measured" in capsys.readouterr().out


@pytest.mark.skipif(not REPORT.exists(), reason="nothing is measured yet")
def test_the_report_and_the_default_are_what_the_records_and_the_rule_give(monkeypatch):
    monkeypatch.delenv("CONTEXT_LINKS", raising=False)
    arms = {
        path.stem: load_contexts(path)
        for path in (RECORDS / f"{n}.json" for n in ("round-1", "round-2", "round-3", "control"))
        if path.exists()
    }
    assert REPORT.read_text(encoding="utf-8") == render(NAMES, arms)
    assert Settings(_env_file=None).context_links == winner(NAMES, arms)
