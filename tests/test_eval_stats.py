import pytest

from coderag.eval.stats import agreement, mean, spearman, weighted_kappa


def test_spearman_is_one_for_the_same_order_and_minus_one_for_the_reverse():
    assert spearman([1, 2, 3, 4], [10, 20, 30, 45]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)


def test_spearman_handles_ties_and_has_no_value_for_a_constant_series():
    assert spearman([1, 1, 2, 3], [1, 2, 3, 3]) == pytest.approx(8 / 9)
    assert spearman([5, 5, 5, 5], [1, 2, 3, 4]) is None
    assert spearman([1, 2], [1, 2]) is None


def test_kappa_is_one_for_perfect_agreement_and_near_zero_for_chance():
    scores = [1, 2, 3, 4, 5, 3, 4]
    assert weighted_kappa(scores, scores) == pytest.approx(1.0)
    assert weighted_kappa([1, 5, 1, 5], [5, 1, 1, 5]) < 0.5
    assert weighted_kappa([3, 3, 3], [3, 3, 3]) is None  # one score only: nothing to measure


def test_a_near_miss_costs_less_than_a_far_one():
    near = weighted_kappa([1, 2, 3, 4, 5, 4], [2, 2, 3, 4, 5, 5])
    far = weighted_kappa([1, 2, 3, 4, 5, 4], [5, 2, 3, 4, 1, 1])
    assert near > far


def test_agreement_counts_exact_and_near_pairs():
    result = agreement([5, 4, 3, 2], [5, 3, 3, 4])

    assert result.pairs == 4 and result.exact == 0.5 and result.within_one == 0.75
    assert result.mean_abs_diff == pytest.approx(0.75)
    assert agreement([], []) is None


def test_mean():
    assert mean([1, 2, 3]) == 2 and mean([]) is None
