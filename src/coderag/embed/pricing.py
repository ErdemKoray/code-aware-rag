"""The list price of embedding tokens, for the cost estimates in logs and reports (decision E6).

Only prices that were read from the provider's pricing page are listed. `voyage-code-3` has no
free tokens: the estimate is the list price of the tokens, which is what is charged (the exact
amount is on the provider's dashboard). `voyage-4` has free tokens for every account (the first
200 million), so the estimate is what the tokens would cost without them.
"""

# US dollars per million tokens (docs.voyageai.com/docs/pricing, read 2026-12-24 and 2026-12-28).
PRICE_PER_MILLION_TOKENS_USD: dict[str, float] = {
    "voyage-code-3": 0.18,
    "voyage-4": 0.06,
}
# Tokens that are free for every account, per the same page (shared by the models of a family).
FREE_TOKENS: dict[str, int] = {
    "voyage-4": 200_000_000,
}


def estimate_cost(model: str, tokens: int) -> float | None:
    """The list price of tokens for a model in US dollars, or None for a model without a price."""
    price = PRICE_PER_MILLION_TOKENS_USD.get(model)
    return None if price is None else tokens * price / 1_000_000


def format_cost(cost: float | None) -> str:
    """A cost for a log line: `$0.0012`, or `unknown price`."""
    return "unknown price" if cost is None else f"${cost:.4f}"
