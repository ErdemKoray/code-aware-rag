"""The rule of sprint 28 for the links of the front end, on records made up here."""

import pytest

from coderag.config import Settings
from coderag.eval.cross_stack import Layer
from coderag.eval.cross_stack_report import load_contexts
from coderag.eval.cross_stack_run import ArmRecord, ContextRecord, PlaceFound
from coderag.eval.front_links import (
    BASELINE,
    RECORDS,
    REPORT,
    TODAY,
    checks,
    moved,
    render,
    winner,
)
from coderag.graph.related import LINKS

SIZES = {Layer.UI: 101, Layer.API: 53, Layer.SERVICE: 48, Layer.DATA: 57}


def arm(ui=95, ui_lines=85, api=32, service=34, data=33, full=10):
    """One question for each required file, and `full` of them whole on their own."""
    held = {Layer.UI: ui, Layer.API: api, Layer.SERVICE: service, Layer.DATA: data}
    records = []
    for layer, size in SIZES.items():
        for number in range(size):
            there = number < held[layer]
            lines = there and (layer is not Layer.UI or number < ui_lines)
            place = PlaceFound(layer.value, f"{layer.value}{number}", there, lines)
            missing = PlaceFound(layer.value, place.file, False, False)
            alone = layer is Layer.UI and number < full
            required = (place,) if alone else (place, missing)
            record = ArmRecord(1, required, (), ())
            records.append(
                ContextRecord(f"{layer.value}{number}", "tempo", "read", {TODAY: record})
            )
    return records


def test_the_committed_baseline_has_the_numbers_the_rule_was_written_on():
    found = {check.name: check.found for check in checks(load_contexts(BASELINE))}

    assert (found["full chains"], found["files"]) == (10, 169)
    assert (found["ui by lines"], found["api files"]) == (75, 32)
    assert (found["service files"], found["data files"]) == (34, 33)


@pytest.mark.parametrize(
    "worse",
    [{"ui": 89}, {"ui_lines": 79}, {"api": 30}, {"service": 32}, {"data": 31}, {"full": 9}],
)
def test_every_condition_can_stop_an_arm(worse):
    names, good, bad = arm(ui=85, ui_lines=75), arm(), arm(**worse)

    assert all(check.holds for check in checks(good))
    assert [check.holds for check in checks(bad)].count(False) == 1
    assert winner({"names": names, "resolved": bad, "requests": good}) == "requests"
    assert winner({"names": names, "resolved": bad, "requests": bad}) == "names"


def test_more_ui_by_lines_wins_then_more_ui_files_then_resolved():
    def of(resolved, requests):
        return winner({"names": arm(ui_lines=75), "resolved": resolved, "requests": requests})

    assert of(arm(ui=99, ui_lines=81), arm(ui=91, ui_lines=82)) == "requests"
    assert of(arm(ui=91, ui_lines=82), arm(ui=92, ui_lines=82)) == "requests"
    assert of(arm(), arm()) == "resolved"


def test_the_report_says_what_came_and_what_went():
    names, resolved = arm(ui=94, ui_lines=75, api=33), arm(ui_lines=85)

    assert moved(names, resolved, by_lines=False) == (["ui94 `ui94`"], ["api32 `api32`"])
    text = render({"names": names, "resolved": resolved, "requests": arm(ui=80, ui_lines=80)})
    assert "| ui by lines | 80 | **75** | 85 | 80 |" in text
    assert "The rule gives `CONTEXT_LINKS=resolved`" in text


def test_the_committed_records_keep_the_baseline_and_give_the_default(monkeypatch):
    monkeypatch.delenv("CONTEXT_LINKS", raising=False)
    arms = {name: load_contexts(RECORDS / f"{name}.json") for name in LINKS}

    assert (RECORDS / "names.json").read_text("utf-8") == BASELINE.read_text("utf-8")
    assert render(arms) == REPORT.read_text(encoding="utf-8")
    assert Settings(_env_file=None).context_links == winner(arms) == "names"
