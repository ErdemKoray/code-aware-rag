import math

import pytest

from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.metrics import measure
from coderag.eval.sweep import (
    Axes,
    Candidates,
    choose,
    collect,
    departure,
    objective,
    outcomes_of,
    render_sweep,
    sweep,
)
from coderag.index.fusion import FusionParams
from coderag.index.store import Hit


def hit(path: str, is_test: bool = False) -> Hit:
    return Hit(1.0, path, path, "f", "function", 1, 5, is_test, "")


def question(name: str, file: str) -> GoldenQuestion:
    return GoldenQuestion(
        id=name,
        question=f"Where is the thing called {name} defined?",
        type=QuestionType.DEFINITION,
        expected_files=(file,),
        expected_symbols=(f"{file}::f",),
    )


# Question g01 is answered by src/a.py. Dense has it second (after a test chunk), sparse first.
# Question g02 is answered by src/b.py: dense first, sparse not at all.
CANDIDATES = [
    Candidates(
        question("g01", "src/a.py"),
        dense=(hit("tests/t.py", True), hit("src/a.py")),
        sparse=(hit("src/a.py"), hit("tests/t.py", True)),
    ),
    Candidates(question("g02", "src/b.py"), dense=(hit("src/b.py"),), sparse=(hit("src/x.py"),)),
]


def test_the_candidates_are_fused_with_the_parameters_and_judged():
    plain = outcomes_of(CANDIDATES, FusionParams(k=60))
    # g01: src/a.py = 1/62 + 1/61 beats the test chunk = 1/61 + 1/62 only by the tie rule
    # (path order: "src/a.py" < "tests/t.py"), so it is first; g02: b.py = 1/61 first.
    assert [o.file_rank for o in plain] == [1, 1]

    lowered = outcomes_of(CANDIDATES, FusionParams(k=60, test_weight=0.5))
    assert [o.file_rank for o in lowered] == [1, 1]

    dense_only = outcomes_of(CANDIDATES, FusionParams(sparse_weight=0.0))
    assert [o.file_rank for o in dense_only] == [2, 1]  # dense puts the test chunk first

    sparse_only = outcomes_of(CANDIDATES, FusionParams(dense_weight=0.0))
    assert [o.file_rank for o in sparse_only] == [1, None]


def test_the_candidate_depth_cuts_what_each_channel_contributes():
    deep = Candidates(
        question("g03", "src/c.py"),
        dense=(hit("src/x.py"), hit("src/y.py"), hit("src/c.py")),
        sparse=(),
    )

    assert outcomes_of([deep], FusionParams(depth=3))[0].file_rank == 3
    assert outcomes_of([deep], FusionParams(depth=2))[0].file_rank is None


def test_collect_asks_both_channels_for_the_depth_and_reports_progress():
    asked, seen = [], []

    found = collect(
        [question("g01", "src/a.py")],
        lambda text, limit: asked.append(("dense", limit)) or [hit("src/a.py")],
        lambda text, limit: asked.append(("sparse", limit)) or [],
        depth=40,
        on_question=lambda n, total: seen.append((n, total)),
    )

    assert asked == [("dense", 40), ("sparse", 40)] and seen == [(1, 1)]
    assert found[0].dense[0].path == "src/a.py" and found[0].sparse == ()


def test_the_axes_have_neighbours_one_step_away_and_none_beyond_the_edge():
    axes = Axes(k=(10, 60), sparse_weight=(0.5, 1.0, 2.0), test_weight=(1.0,))

    assert len(axes.points()) == 6
    assert sorted(axes.neighbours((0, 1, 0))) == [(0, 0, 0), (0, 2, 0), (1, 1, 0)]
    assert sorted(axes.neighbours((0, 0, 0))) == [(0, 1, 0), (1, 0, 0)]
    assert axes.params((1, 2, 0)) == FusionParams(
        k=60, sparse_weight=2.0, test_weight=1.0, depth=50
    )


def test_the_smooth_objective_averages_a_setting_with_its_neighbours():
    axes = Axes(k=(60,), sparse_weight=(0.0, 1.0, 2.0), test_weight=(1.0,))
    scored = sweep(CANDIDATES, axes, lambda q: q.id == "g01")
    by_point = {s.point: s for s in scored}

    values = {p: objective(s.metrics) for p, s in by_point.items()}
    # Sparse weight 0 is dense only (ranks 2 and 1): MRR 3/4, recall 1.
    assert values[(0, 0, 0)] == pytest.approx((1 / 2 + 1) / 2 + 1.0)
    assert by_point[(0, 1, 0)].smooth == pytest.approx(
        (values[(0, 0, 0)] + values[(0, 1, 0)] + values[(0, 2, 0)]) / 3
    )
    assert by_point[(0, 0, 0)].smooth == pytest.approx((values[(0, 0, 0)] + values[(0, 1, 0)]) / 2)


def test_the_halves_are_scored_apart():
    axes = Axes(k=(60,), sparse_weight=(0.0,), test_weight=(1.0,))

    (only,) = sweep(CANDIDATES, axes, lambda q: q.id == "g01")

    assert only.first.questions == 1 and only.second.questions == 1
    assert only.first.mrr == pytest.approx(0.5) and only.second.mrr == pytest.approx(1.0)
    assert only.metrics.questions == 2


def test_the_departure_from_plain_rrf_is_zero_for_plain_rrf():
    assert departure(FusionParams(k=60)) == 0.0
    assert departure(FusionParams(k=10, sparse_weight=0.5, test_weight=1.0)) == pytest.approx(
        math.log(6) + math.log(2)
    )


def test_the_chosen_setting_is_the_plainest_one_on_the_plateau():
    axes = Axes(k=(10, 60), sparse_weight=(1.0,), test_weight=(1.0,))
    scored = sweep(CANDIDATES, axes, lambda q: q.id == "g01")
    # Both settings do the same on this tiny set, so the plateau holds both: k=60 is plainer.

    assert choose(scored).params.k == 60


def test_the_report_names_the_chosen_setting_its_neighbours_and_the_halves():
    axes = Axes(k=(10, 60), sparse_weight=(0.5, 1.0), test_weight=(0.8, 1.0))
    scored = sweep(CANDIDATES, axes, lambda q: q.id == "g01")
    references = {"dense only": measure(outcomes_of(CANDIDATES, FusionParams(sparse_weight=0.0)))}

    report = render_sweep(CANDIDATES, scored, axes, references, "g01", "g02", top=3)

    assert report.startswith("# Hybrid retrieval: sweep of the fusion settings")
    assert "| dense only | 0.750 |" in report
    assert "## The setting chosen, and its neighbours" in report and "chosen: k=" in report
    assert "## One half against the other" in report and "| best on g01 |" in report
    assert report.count("\n| k=") >= 3 and "**Test weight**" in report
    assert report.endswith("\n") and "\r" not in report
