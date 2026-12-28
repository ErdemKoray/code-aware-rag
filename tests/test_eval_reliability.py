from coderag.eval.answer_report import lowest, render_answers
from coderag.eval.answers import (
    AnswerRecord,
    AnswerSection,
    CitationRecord,
    JudgementRecord,
)
from coderag.eval.reliability import (
    THRESHOLDS,
    consistency,
    judge_agreement,
    means,
    render_reliability,
    signal_correlations,
)

SMALL, LARGE = "claude-haiku-5-5", "claude-sonnet-5-6"


def judgement(judge, repeat, correctness, grounded=4, cited=4) -> JudgementRecord:
    scores = {"correctness": correctness, "groundedness": grounded, "citations": cited}
    return JudgementRecord(judge, repeat, scores, {c: f"{c} reason" for c in scores}, 0.001, False)


def record(number, judgements, *, mentioned=(True, True), recall=1.0, invalid=0, **changes):
    citations = tuple(CitationRecord(f"[a.py:L{n}-{n + 1}]", n > invalid, "") for n in range(1, 4))
    values = {
        "id": f"g{number:02d}",
        "type": "flow" if number % 2 else "definition",
        "source": "source" if number % 3 else "tests",
        "status": "ANSWERED",
        "answer": f"Answer {number}.",
        "model": SMALL,
        "from_cache": False,
        "stop_reason": "end_turn",
        "cost_usd": 0.01,
        "paid_usd": 0.01,
        "seconds": 1.0,
        "input_tokens": 100,
        "output_tokens": 50,
        "context_tokens": 90,
        "blocks": (),
        "expected_files_in_context": (True,) * round(recall * 2)
        + (False,) * (2 - round(recall * 2)),
        "place_in_context": recall == 1.0,
        "citations": citations,
        "uncited": False,
        "points_mentioned": mentioned,
        "judgements": tuple(judgements),
        "expected_files": ("a.py", "b.py"),
    }
    return AnswerRecord(**{**values, **changes})


def section(records, judges=(SMALL,), repeats=1) -> AnswerSection:
    return AnswerSection(
        model=SMALL,
        judges=judges,
        repeats=repeats,
        settings={"effort": "low"},
        records=tuple(records),
    )


def graded(first_scores, second_scores, judges=(SMALL, SMALL), repeats=(1, 2)):
    return section(
        [
            record(n, [judgement(judges[0], repeats[0], a), judgement(judges[1], repeats[1], b)])
            for n, (a, b) in enumerate(zip(first_scores, second_scores, strict=True), start=1)
        ],
        judges=(SMALL,) if judges[0] == judges[1] else judges,
        repeats=2 if judges[0] == judges[1] else 1,
    )


def test_the_same_scores_twice_are_perfectly_consistent():
    result = consistency(graded([1, 3, 5, 4, 2], [1, 3, 5, 4, 2]))["correctness"]

    assert result is not None
    assert (result.pairs, result.exact, result.within_one, result.kappa) == (5, 1.0, 1.0, 1.0)


def test_scores_that_move_a_lot_are_not_consistent():
    result = consistency(graded([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]))["correctness"]

    assert result is not None and result.kappa < THRESHOLDS["kappa"]
    assert result.within_one < THRESHOLDS["within_one"]


def test_two_judges_are_compared_on_the_same_answers():
    result = judge_agreement(
        graded([2, 3, 4, 5], [3, 3, 4, 4], judges=(SMALL, LARGE), repeats=(1, 1)), SMALL, LARGE
    )["correctness"]

    assert result is not None and result.pairs == 4
    assert result.exact == 0.5 and result.within_one == 1.0


def test_a_criterion_nobody_scored_twice_has_no_agreement():
    one = section([record(1, [judgement(SMALL, 1, 5)])])

    assert consistency(one)["correctness"] is None


def test_correctness_follows_the_key_points_and_the_context():
    answers = [
        record(1, [judgement(SMALL, 1, 5)], mentioned=(True, True, True), recall=1.0),
        record(2, [judgement(SMALL, 1, 4)], mentioned=(True, True, False), recall=1.0),
        record(3, [judgement(SMALL, 1, 2)], mentioned=(True, False, False), recall=0.5),
        record(4, [judgement(SMALL, 1, 1)], mentioned=(False, False, False), recall=0.0),
    ]

    rows = {
        (r.criterion, r.signal.split(" (")[0]): r for r in signal_correlations(section(answers))
    }

    keypoints = rows[("correctness", "key points mentioned")]
    assert keypoints.pairs == 4 and keypoints.holds and keypoints.rho is not None
    assert rows[("correctness", "expected files in the context")].holds


def test_groundedness_should_fall_with_invalid_citations():
    answers = [
        record(1, [judgement(SMALL, 1, 5, grounded=5)], invalid=0),
        record(2, [judgement(SMALL, 1, 5, grounded=3)], invalid=1),
        record(3, [judgement(SMALL, 1, 5, grounded=1)], invalid=2),
    ]

    (row,) = [r for r in signal_correlations(section(answers)) if "invalid" in r.signal]

    assert row.expected == "negative" and row.holds is True


def test_a_signal_without_variation_gives_no_verdict():
    answers = [record(n, [judgement(SMALL, 1, 3 + n % 2)]) for n in range(1, 5)]

    (row,) = [r for r in signal_correlations(section(answers)) if "invalid" in r.signal]

    assert row.rho is None and row.holds is None


def test_means_leave_out_what_the_judge_could_not_read():
    broken = JudgementRecord(SMALL, 1, None, {}, 0.0, False)
    result = means(section([record(1, [judgement(SMALL, 1, 5)]), record(2, [broken])]))

    assert result["correctness"] == 5.0


def test_the_reliability_report_has_the_three_checks():
    data = graded([2, 3, 4, 5, 1], [2, 3, 4, 4, 1])

    text = "\n".join(render_reliability("Development run", data))

    assert "## Development run" in text and "scored the same answers twice" in text
    assert "against signals that need no model" in text and "Kappa (w)" in text


def test_the_answer_report_has_every_part():
    answers = [
        record(1, [judgement(SMALL, 1, 5)]),
        record(2, [judgement(SMALL, 1, 1)], recall=0.0),
        record(3, [judgement(SMALL, 1, 2)], recall=1.0),
        record(4, [], status="NO_CONTEXT", answer="", citations=(), points_mentioned=(False,)),
    ]

    text = "\n".join(render_answers(section(answers)))

    for part in (
        "## Answer quality",
        "### By question type",
        "### By where the answer is",
        "### When an answer goes wrong",
        "### The 5 lowest scored answers",
        "### Per question",
        "### g02 (ANSWERED, claude-haiku-5-5)",
    ):
        assert part in text
    assert "cause by the rule: search" in text and "cause by the rule: generation" in text


def test_the_lowest_answers_are_the_least_correct_first():
    answers = [record(n, [judgement(SMALL, 1, score)]) for n, score in enumerate([5, 2, 4, 1], 1)]

    assert [r.id for r in lowest(section(answers), 2)] == ["g04", "g02"]


def test_groundedness_should_rise_with_the_names_the_context_has():
    answers = [
        record(1, [judgement(SMALL, 1, 5, grounded=5)], identifiers=4, identifiers_in_context=4),
        record(2, [judgement(SMALL, 1, 5, grounded=4)], identifiers=4, identifiers_in_context=3),
        record(3, [judgement(SMALL, 1, 5, grounded=2)], identifiers=4, identifiers_in_context=1),
        record(4, [judgement(SMALL, 1, 5, grounded=3)], identifiers=0),  # names nothing: left out
    ]

    (row,) = [r for r in signal_correlations(section(answers)) if "identifiers" in r.signal]

    assert row.pairs == 3 and row.expected == "positive" and row.holds is True
