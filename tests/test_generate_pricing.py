import pytest

from coderag.generate.base import Usage
from coderag.generate.pricing import PRICES, cost_usd


def test_a_call_is_priced_per_kind_of_token():
    usage = Usage(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_write_tokens=1_000_000,
        cache_read_tokens=1_000_000,
    )

    # Sonnet 5.6: input $2, output $10, 5-minute cache write $2.50, cache read $0.10 per million.
    assert cost_usd("claude-sonnet-5-6", usage) == pytest.approx(2 + 10 + 2.5 + 0.1)


def test_a_small_call_with_the_numbers_worked_out_by_hand():
    usage = Usage(input_tokens=1_200, output_tokens=500, cache_write_tokens=5_000)

    # Haiku 5.5: 1200 x 0.10 + 500 x 0.50 + 5000 x 0.125 = 120 + 250 + 625 = 995 micro-dollars.
    assert cost_usd("claude-haiku-5-5", usage) == pytest.approx(0.000995)


def test_haiku_costs_more_for_a_prompt_over_100_000_tokens_cache_included():
    small = Usage(input_tokens=1_000_000)
    long_by_cache = Usage(input_tokens=1_000, cache_read_tokens=100_000)

    assert cost_usd("claude-haiku-5-5", small) == pytest.approx(0.5)  # over the line: $0.50 / M
    assert cost_usd("claude-haiku-5-5", long_by_cache) == pytest.approx(
        1_000 * 0.50 / 1e6 + 100_000 * 0.05 / 1e6
    )
    assert cost_usd("claude-haiku-5-5", Usage(input_tokens=100_000)) == pytest.approx(0.01)


def test_a_model_without_a_price_has_no_cost_and_nothing_is_guessed():
    assert cost_usd("some-other-model", Usage(input_tokens=1_000)) is None


def test_the_cache_prices_follow_the_rules_of_the_list():
    for model in PRICES.values():
        for price in (model.standard, model.long):
            if price is None:
                continue
            assert price.cache_write == pytest.approx(price.input * 1.25)
            assert price.cache_read < price.input


def test_the_usage_adds_up():
    total = Usage(1, 2, 3, 4) + Usage(10, 20, 30, 40)

    assert total == Usage(11, 22, 33, 44) and total.prompt_tokens == 11 + 33 + 44
