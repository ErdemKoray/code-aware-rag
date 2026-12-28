import pytest

from coderag.context.build import ContextParams
from coderag.context.expand import ExpandParams
from coderag.eval.ablation import (
    CONFIG_KEYS,
    CONFIGS,
    FILL_SEEDS,
    chosen_configs,
    context_params,
    ranked_search,
)
from coderag.eval.stats import paired_difference
from coderag.index.fusion import FusionParams

BASE = ContextParams(expand=ExpandParams(seeds=10, per_result=2), budget=8_000)


def by_key(key: str):
    return next(config for config in CONFIGS if config.key == key)


def test_each_numbered_configuration_changes_one_thing_from_the_one_before():
    numbered = [by_key(key) for key in "12345"]

    for before, after in zip(numbered, numbered[1:], strict=False):
        fields = ("chunks", "mode", "graph", "rerank", "fill")
        assert sum(getattr(before, f) != getattr(after, f) for f in fields) == 1


def test_the_graph_is_the_only_difference_in_the_context_settings():
    without, with_graph = context_params(by_key("3"), BASE), context_params(by_key("4"), BASE)

    assert without.expand.per_result == 0 and with_graph.expand.per_result == 2
    assert without.expand.seeds == with_graph.expand.seeds == 10
    assert without.budget == with_graph.budget == 8_000


def test_the_control_fills_the_same_budget_with_more_results():
    params = context_params(by_key("1b"), BASE)

    assert params.expand.seeds == FILL_SEEDS and params.expand.per_result == 0
    assert params.budget == BASE.budget


def test_the_measured_configurations_do_not_follow_a_fill_setting():
    filled = ContextParams(expand=ExpandParams(seeds=10, per_result=2, fill_to=50), budget=8_000)

    assert {context_params(config, filled).expand.fill_to for config in CONFIGS} == {0}


def test_configurations_are_chosen_by_key_in_their_fixed_order():
    assert [c.key for c in chosen_configs(None)] == list(CONFIG_KEYS)
    assert [c.key for c in chosen_configs("4, 1")] == ["1", "4"]
    for wrong in ("9", "", "1,x"):
        with pytest.raises(ValueError, match="unknown configuration"):
            chosen_configs(wrong)


def test_a_rerank_configuration_needs_a_reranker():
    with pytest.raises(ValueError, match="needs a reranker"):
        ranked_search(by_key("5"), None, None, FusionParams())


def test_a_paired_difference_counts_and_brackets_the_mean():
    found = paired_difference([1, 2, 3, 4, 5], [2, 2, 5, 3, 5])

    assert found is not None
    assert (found.pairs, found.better, found.worse) == (5, 2, 1)
    assert found.mean == pytest.approx(0.4) and found.low <= found.mean <= found.high
    assert paired_difference([1, 2, 3, 4, 5], [2, 2, 5, 3, 5]) == found


def test_a_constant_difference_has_no_spread_and_no_pairs_give_nothing():
    found = paired_difference([1, 2, 3], [2, 3, 4])

    assert found is not None and (found.low, found.high) == (1, 1)
    assert paired_difference([], []) is None
    with pytest.raises(ValueError, match="length"):
        paired_difference([1], [])
