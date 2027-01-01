"""The measurement of the tracer (sprint 31): its records and its comparisons."""

from coderag.eval.cross_stack_report import load_contexts
from coderag.eval.tracer_run import BEFORE, LINKS, RUNS, changed, main


def test_the_masker_alone_changed_two_contexts() -> None:
    for links in LINKS:
        after = load_contexts(RUNS / f"contexts-{links}.json")
        assert changed(load_contexts(BEFORE[links]), after) == ["t02", "t08"]


def test_recorded_contexts_are_not_written_again(capsys) -> None:
    assert main(["contexts"]) == 1
    assert "not written again" in capsys.readouterr().err
