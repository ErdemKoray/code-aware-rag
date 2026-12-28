"""What a call costs, from the list prices of the Anthropic API (decision G3).

Prices are US dollars per million tokens, from the pricing page of the documentation on
2026-12-28 (https://platform.claude.com/docs/en/about-claude/pricing). A model that is not in the
table has no price: the cost is None, never a guess. Claude Haiku 5.5 costs more for a prompt of
more than 100 000 tokens (all of its input tokens, cache reads and writes included); the
packed context is far below that, but the rule is kept so the number stays right.
"""

from dataclasses import dataclass

from coderag.generate.base import Usage

PRICE_DATE = "2026-12-28"


@dataclass(frozen=True, slots=True)
class Price:
    input: float  # base input tokens
    output: float
    cache_write: float  # a 5-minute cache write (1.25 x input)
    cache_read: float  # a cache hit


@dataclass(frozen=True, slots=True)
class ModelPrice:
    standard: Price
    long: Price | None = None  # for prompts over `long_after` tokens
    long_after: int = 100_000

    def for_prompt(self, prompt_tokens: int) -> Price:
        if self.long is not None and prompt_tokens > self.long_after:
            return self.long
        return self.standard


PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(
        Price(0.10, 0.50, 0.125, 0.01), long=Price(0.50, 2.50, 0.625, 0.05)
    ),
    "claude-sonnet-5-6": ModelPrice(Price(2.00, 10.00, 2.50, 0.10)),
}


def cost_usd(model: str, usage: Usage) -> float | None:
    """The dollars a call with this usage costs, or None for a model without a price."""
    known = PRICES.get(model)
    if known is None:
        return None
    price = known.for_prompt(usage.prompt_tokens)
    total = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_write_tokens * price.cache_write
        + usage.cache_read_tokens * price.cache_read
    )
    return total / 1_000_000
