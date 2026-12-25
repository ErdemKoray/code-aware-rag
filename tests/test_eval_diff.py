from dataclasses import replace

import pytest

from coderag.eval.diff import BETTER, LOST, SAME, WON, WORSE, compare_runs, render_comparison
from coderag.eval.run import EvalRun, HitRecord, QuestionRecord


def record(name: str, rank: int | None, kind: str = "definition", source: str = "source"):
    hits = (HitRecord("fastapi/a.py", 1, 5, "f", "function", 0.5),) if rank else ()
    return QuestionRecord(
        id=name,
        type=kind,
        source=source,
        question=f"Where is the thing called {name} defined?",
        expected_files=("fastapi/a.py",),
        file_ranks=(rank,),
        place_rank=None,
        hits=hits,
    )


def run(mode: str, questions, **changes) -> EvalRun:
    values = {
        "run_id": f"20261225-100000-{mode}-abc1234",
        "created_at": "2026-12-25T10:00:00+00:00",
        "mode": mode,
        "commit": "abc1234" + "0" * 33,
        "dirty": False,
        "repository": "fastapi@f5c6e9b",
        "golden_sha256": "a" * 64,
        "golden_questions": len(questions),
        "depth": 10,
        "settings": {},
        "query_cache": None,
        "questions": tuple(questions),
    }
    return EvalRun(**{**values, **changes})


# A finds q1 at 1, q3 at 4, q5 at 2; B finds q1 at 3, q2 at 2, q5 at 1. Neither finds q4.
A = run(
    "dense",
    [
        record("q1", 1),
        record("q2", None, "flow"),
        record("q3", 4, "flow", "tests"),
        record("q4", None),
        record("q5", 2),
    ],
)
B = run(
    "sparse",
    [
        record("q1", 3),
        record("q2", 2, "flow"),
        record("q3", None, "flow", "tests"),
        record("q4", None),
        record("q5", 1),
        record("q6", 1),
    ],
)


def test_each_question_is_won_lost_better_worse_or_the_same():
    comparison = compare_runs(A, B)

    assert {c.id: c.status for c in comparison.changes} == {
        "q1": WORSE,  # 1 -> 3
        "q2": WON,  # not found -> 2
        "q3": LOST,  # 4 -> not found
        "q4": SAME,  # not found in either
        "q5": BETTER,  # 2 -> 1
    }
    assert [c.id for c in comparison.with_status(WON)] == ["q2"]
    assert (comparison.changes[0].rank_a, comparison.changes[0].rank_b) == (1, 3)


def test_the_same_rank_is_the_same():
    same = compare_runs(A, A)

    assert {c.status for c in same.changes} == {SAME}


def test_only_the_questions_both_runs_asked_are_compared():
    comparison = compare_runs(A, B)

    assert comparison.only_in_b == ("q6",) and comparison.only_in_a == ()
    assert len(comparison.changes) == 5
    metrics_a, metrics_b = comparison.metrics()
    assert metrics_a.questions == metrics_b.questions == 5


def test_the_measures_of_the_common_questions_are_worked_out_by_hand():
    metrics_a, metrics_b = compare_runs(A, B).metrics()

    assert metrics_a.hit_count(5) == 3 and metrics_b.hit_count(5) == 3  # A: q1 q3 q5; B: q1 q2 q5
    assert metrics_a.mrr == pytest.approx((1 + 0 + 1 / 4 + 0 + 1 / 2) / 5)  # 0.35
    assert metrics_b.mrr == pytest.approx((1 / 3 + 1 / 2 + 0 + 0 + 1) / 5)  # 0.36667


def test_runs_of_other_golden_sets_repositories_or_depths_come_with_a_warning():
    other = replace(B, golden_sha256="b" * 64, repository="fastapi@other", depth=5)

    warnings = compare_runs(A, other).warnings

    assert len(warnings) == 3
    assert any("golden sets differ" in w for w in warnings)
    assert any("repositories differ" in w for w in warnings)
    assert any("10 and 5 results" in w for w in warnings)
    assert compare_runs(A, B).warnings == ()


def test_the_report_lists_the_won_and_the_lost_questions_and_the_deltas():
    report = render_comparison(compare_runs(A, B))

    assert report.startswith("# Evaluation comparison")
    assert "`20261225-100000-dense-abc1234` (dense, code abc1234," in report
    assert "5 questions asked by both" in report
    assert "Only in A: none. Only in B: q6." in report
    assert "| Hit@10 | 3/5 (60%) | 3/5 (60%) | +0 |" in report
    assert "| MRR | 0.350 | 0.367 | +0.017 |" in report
    assert "Won 1, lost 1; of those found by both, better rank 1, worse rank 1" in report
    won = report.split("## Questions won (1)")[1].split("## Questions lost")[0]
    assert "| q2 | flow | source | - | 2 |" in won
    lost = report.split("## Questions lost (1)")[1].split("## Better rank")[0]
    assert "| q3 | flow | tests | 4 | - |" in lost
    # q1, q5 are found by both, q3 only by A, q2 only by B, q4 by neither.
    assert (
        "Found by both: 2. Only by A: 1. Only by B: 1. By neither: 1. By at least one: 4 of 5."
        in report
    )
    assert "## Better rank in B (1)" in report and "## Worse rank in B (1)" in report
    assert "| flow | 2 | 1 -> 1 |" in report
    assert "| tests | 1 | 1 -> 0 |" in report
    assert report.endswith("\n") and "\r" not in report


def test_a_comparison_without_changes_says_none():
    report = render_comparison(compare_runs(A, A))

    assert "## Questions won (0)\n\nNone." in report
