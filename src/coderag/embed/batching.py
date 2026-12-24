"""Splitting many texts into requests (decision E8).

A request may carry at most 1 000 texts and, for `voyage-code-3`, 120 000 tokens in all. The
texts keep their order and are cut into runs: a run ends when the next text would pass the
count or the (estimated) token budget. A text that alone passes the budget gets a run of its
own: the service cuts it to the context length, which is better than failing the whole call.
"""

from collections.abc import Callable, Sequence

DEFAULT_MAX_TEXTS = 128
DEFAULT_MAX_TOKENS = 100_000  # under the 120 000 of the service: the count is an estimate


def batch_end(
    texts: Sequence[str],
    start: int,
    token_count: Callable[[str], int],
    max_texts: int = DEFAULT_MAX_TEXTS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> int:
    """Where the run that starts at `start` ends (exclusive); always at least one text.

    The budget is a parameter of each call, so it can change between two runs (the service may
    tell a lower limit than the one that was assumed).
    """
    if max_texts <= 0 or max_tokens <= 0:
        raise ValueError("max_texts and max_tokens must be positive")
    end, used = start, 0
    while end < len(texts) and end - start < max_texts:
        tokens = token_count(texts[end])
        if end > start and used + tokens > max_tokens:
            break
        end += 1
        used += tokens
    return end


def make_batches(
    texts: Sequence[str],
    token_count: Callable[[str], int],
    max_texts: int = DEFAULT_MAX_TEXTS,
    max_tokens: int = DEFAULT_MAX_TOKENS,
) -> list[list[str]]:
    """The texts in order, as runs of at most max_texts texts and about max_tokens tokens."""
    if max_texts <= 0 or max_tokens <= 0:
        raise ValueError("max_texts and max_tokens must be positive")
    batches: list[list[str]] = []
    start = 0
    while start < len(texts):
        end = batch_end(texts, start, token_count, max_texts, max_tokens)
        batches.append(list(texts[start:end]))
        start = end
    return batches
