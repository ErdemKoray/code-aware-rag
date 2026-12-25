"""The measures, checked against numbers worked out by hand."""

import pytest

from coderag.eval.golden import GoldenQuestion, QuestionType
from coderag.eval.metrics import (
    MIXED,
    SOURCE,
    SOURCES,
    TESTS,
    Outcome,
    answer_source,
    breakdown,
    measure,
    outcome_of,
)


def outcome(
    name: str, ranks: tuple[int | None, ...], place: int | None = None, **changes
) -> Outcome:
    values = {"type": "definition", "source": SOURCE}
    return Outcome(id=name, file_ranks=ranks, place_rank=place, **{**values, **changes})


# Five questions, worked out by hand:
#
#   id  expected files  ranks of their first chunks  first rank  recall@5  recall@10  1/rank
#   a   1               1                            1           1         1          1
#   b   2               3 and 8                      3           1/2       1          1/3
#   c   1               not found                    -           0         0          0
#   d   3               7 only                       7           0         1/3        1/7
#   e   1               5                            5           1         1          1/5
HAND = [
    outcome("a", (1,)),
    outcome("b", (3, 8)),
    outcome("c", (None,)),
    outcome("d", (7, None, None)),
    outcome("e", (5,)),
]


def test_the_rank_of_a_question_is_the_first_of_its_expected_files():
    assert [o.file_rank for o in HAND] == [1, 3, None, 7, 5]
    assert outcome("x", (9, 2, None)).file_rank == 2


def test_hit_at_k_counts_the_questions_with_an_expected_file_in_the_top_k():
    metrics = measure(HAND)

    assert metrics.hit_count(5) == 3  # a, b, e (rank 5 is inside the top 5)
    assert metrics.hit_count(10) == 4  # and d
    assert metrics.hit_rate(5) == pytest.approx(3 / 5)
    assert metrics.hit_rate(10) == pytest.approx(4 / 5)


def test_recall_at_k_is_the_mean_share_of_the_expected_files_found():
    metrics = measure(HAND)

    assert metrics.recall(5) == pytest.approx((1 + 1 / 2 + 0 + 0 + 1) / 5)  # 0.5
    assert metrics.recall(10) == pytest.approx((1 + 1 + 0 + 1 / 3 + 1) / 5)  # 0.66667


def test_mrr_is_the_mean_of_the_reciprocal_first_ranks():
    assert measure(HAND).mrr == pytest.approx((1 + 1 / 3 + 0 + 1 / 7 + 1 / 5) / 5)  # 176/525


def test_place_hits_count_the_questions_with_an_expected_place():
    outcomes = [outcome("a", (1,), place=2), outcome("b", (1,)), outcome("c", (None,), place=9)]

    assert measure(outcomes).places == 2


def test_no_questions_gives_zeros():
    metrics = measure([])

    assert (metrics.questions, metrics.hit_rate(5), metrics.recall(10), metrics.mrr) == (0, 0, 0, 0)


def test_a_question_found_at_rank_one_for_every_file_scores_one_everywhere():
    metrics = measure([outcome("a", (1, 1))])

    assert (metrics.hit_rate(5), metrics.recall(5), metrics.recall(10), metrics.mrr) == (1, 1, 1, 1)


def test_the_breakdown_groups_by_the_key_in_the_given_order_and_skips_empty_groups():
    outcomes = [
        outcome("a", (1,), type="flow"),
        outcome("b", (None,), type="flow"),
        outcome("c", (2,), type="definition"),
    ]

    groups = breakdown(outcomes, lambda o: o.type, ["definition", "how_it_works", "flow"])

    assert [(name, m.questions, m.hit_count(10)) for name, m in groups] == [
        ("definition", 1, 1),
        ("flow", 2, 1),
    ]
    assert groups[1][1].mrr == pytest.approx(0.5)


def test_the_answer_source_follows_the_expected_files():
    assert answer_source(["fastapi/routing.py", "fastapi/params.py"]) == SOURCE
    assert answer_source(["tests/test_a.py", "tests/test_tutorial/test_b.py"]) == TESTS
    assert answer_source(["fastapi/routing.py", "tests/test_a.py"]) == MIXED
    assert set(SOURCES) == {SOURCE, TESTS, MIXED}


def test_outcome_of_needs_one_rank_per_expected_file():
    question = GoldenQuestion(
        id="q1",
        question="Where is the function that lists the items?",
        type=QuestionType.MULTI_FILE,
        expected_files=("fastapi/a.py", "tests/test_b.py"),
        expected_symbols=("fastapi/a.py::f",),
    )

    result = outcome_of(question, (4, None), 2)

    assert (result.id, result.type, result.source) == ("q1", "multi_file", MIXED)
    assert (result.file_ranks, result.place_rank, result.files_expected) == ((4, None), 2, 2)
    with pytest.raises(ValueError, match="one rank is needed"):
        outcome_of(question, (4,), None)
