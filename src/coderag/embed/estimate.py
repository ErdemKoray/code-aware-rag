"""How many tokens a full indexing embeds, and what it would cost, without any API call (E14).

Every chunk of the repository is turned into its embedding text (`embed.text`), the tokens of
that text are estimated (`embed.tokens`), and the texts are cut into requests the way the real
embedder cuts them. The numbers say how long indexing takes under each rate limit and what the
tokens cost at list price. The result is a function of the repository and of the estimate
constant only, so the report is reproducible.
"""

import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from coderag.embed.batching import DEFAULT_MAX_TEXTS, DEFAULT_MAX_TOKENS, batch_end
from coderag.embed.pricing import (
    FREE_TOKENS,
    PRICE_PER_MILLION_TOKENS_USD,
    estimate_cost,
    format_cost,
)
from coderag.embed.text import embedding_text
from coderag.embed.tokens import (
    BUDGET_PIECES_PER_TOKEN,
    PIECES_PER_TOKEN,
    budget_tokens,
    estimate_tokens,
)
from coderag.eval.markdown import number, percent, table
from coderag.graph.build import SourceFile

# (requests a minute, tokens a minute), as the service states them.
UNPAID_LIMITS = (3, 10_000)  # an account without a payment method
BASIC_LIMITS = (2_000, 3_000_000)  # with a payment method
_TOP = 5


@dataclass(frozen=True)
class RunPlan:
    """Indexing under one rate limit."""

    name: str
    requests_per_minute: int
    tokens_per_minute: int
    requests: int
    minutes: float


@dataclass(frozen=True)
class EmbeddingEstimate:
    source: str
    model: str
    files: int
    chunks: int
    text_bytes: int  # the chunks' own text
    embed_bytes: int  # the embedding texts (with the header lines)
    tokens: int  # the best guess
    tokens_cautious: int  # the high guess the requests are sized by
    by_group: dict[str, tuple[int, int]]  # "source"/"tests" -> (chunks, tokens)
    by_kind: dict[str, tuple[int, int]]  # chunk kind -> (chunks, tokens)
    mean: float
    median: float
    p95: int
    largest: tuple[tuple[str, int], ...]  # (label, tokens)
    plans: tuple[RunPlan, ...]


def _percentile(values: Sequence[int], fraction: float) -> int:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * len(ordered)))] if ordered else 0


def _plan(
    name: str, limits: tuple[int, int], budgets: Sequence[int], tokens: int | None = None
) -> RunPlan:
    """The requests and the minutes of embedding texts.

    The requests are cut by the cautious sizes (`budgets`, as the real embedder cuts them); the
    time is the larger of the requests and the best-guess `tokens` (default: the budgets) that
    the limits allow a minute.
    """
    rpm, tpm = limits
    budget = min(DEFAULT_MAX_TOKENS, tpm)
    requests, start = 0, 0
    while start < len(budgets):
        start = batch_end(budgets, start, lambda size: size, DEFAULT_MAX_TEXTS, budget)
        requests += 1
    minutes = max(requests / rpm, (sum(budgets) if tokens is None else tokens) / tpm)
    return RunPlan(name, rpm, tpm, requests, minutes)


def measure_embedding(files: Sequence[SourceFile], model: str, source: str) -> EmbeddingEstimate:
    """Count the embedding texts of the chunks of files."""
    sizes: list[int] = []
    budgets: list[int] = []
    labels: list[str] = []
    text_bytes = embed_bytes = 0
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    kinds: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for file in files:
        for chunk in file.chunks:
            text = embedding_text(chunk)
            tokens = estimate_tokens(text)
            sizes.append(tokens)
            budgets.append(budget_tokens(text))
            labels.append(
                f"{chunk.path}::{chunk.qualname or '<module>'} L{chunk.start_line}-{chunk.end_line}"
            )
            text_bytes += len(chunk.text.encode("utf-8"))
            embed_bytes += len(text.encode("utf-8"))
            for bucket in (groups["tests" if file.is_test else "source"], kinds[chunk.kind.value]):
                bucket[0] += 1
                bucket[1] += tokens
    ranked = sorted(zip(labels, sizes, strict=True), key=lambda item: (-item[1], item[0]))
    return EmbeddingEstimate(
        source=source,
        model=model,
        files=len(files),
        chunks=len(sizes),
        text_bytes=text_bytes,
        embed_bytes=embed_bytes,
        tokens=sum(sizes),
        tokens_cautious=sum(budgets),
        by_group={name: (c, t) for name, (c, t) in sorted(groups.items())},
        by_kind={name: (c, t) for name, (c, t) in sorted(kinds.items())},
        mean=statistics.fmean(sizes) if sizes else 0.0,
        median=statistics.median(sizes) if sizes else 0.0,
        p95=_percentile(sizes, 0.95),
        largest=tuple(ranked[:_TOP]),
        plans=(
            _plan("without a payment method", UNPAID_LIMITS, budgets, sum(sizes)),
            _plan("with a payment method", BASIC_LIMITS, budgets, sum(sizes)),
        ),
    )


def _duration(minutes: float) -> str:
    if minutes < 1:
        return f"{minutes * 60:.0f} s"
    if minutes < 120:
        return f"{minutes:.0f} min"
    return f"{minutes / 60:.1f} h"


def render_embedding_report(e: EmbeddingEstimate) -> str:
    """The markdown of reports/embedding.md."""
    cost = estimate_cost(e.model, e.tokens)
    cautious_cost = estimate_cost(e.model, e.tokens_cautious)
    overhead = percent(e.embed_bytes - e.text_bytes, e.text_bytes)
    groups = [
        [name, number(c), number(t), percent(t, e.tokens)] for name, (c, t) in e.by_group.items()
    ]
    kinds = [
        [f"`{name}`", number(c), number(t), percent(t, e.tokens)]
        for name, (c, t) in e.by_kind.items()
    ]
    plans = [
        [
            p.name,
            f"{number(p.requests_per_minute)} / {number(p.tokens_per_minute)}",
            number(p.requests),
            _duration(p.minutes),
        ]
        for p in e.plans
    ]
    largest = [[f"`{label}`", number(tokens)] for label, tokens in e.largest]
    return (
        "# Embedding estimate\n\n"
        f"What embedding every chunk of the target repository would take, worked out without "
        f"calling the API. Generated by `rag embed-estimate`, see "
        "[Reproducing](#reproducing-the-numbers).\n\n"
        f"- Built from: `{e.source}`; model `{e.model}`\n\n"
        "## Summary\n\n"
        f"- {number(e.chunks)} chunks in {number(e.files)} files, "
        f"about **{number(e.tokens)} tokens** to embed.\n"
        f"- At list price that is about **{format_cost(cost)}** "
        f"({_price_note(e.model)}); by the cautious count {format_cost(cautious_cost)}.\n"
        f"- A full indexing takes about {_duration(e.plans[0].minutes)} without a payment method "
        f"and about {_duration(e.plans[1].minutes)} with one (rate limits, see below).\n\n"
        "## How the tokens are estimated\n\n"
        "The text of a chunk with its header lines (`embed.text`, decision K7) is "
        f"{number(e.embed_bytes)} bytes in all, {overhead} more than the "
        f"chunks' own text ({number(e.text_bytes)} bytes).\n\n"
        "Tokens are not estimated from the size in bytes: indented code is mostly white space, "
        "which costs no tokens, and bytes a token swung between 3.5 and 8.6 in the measurements. "
        "A text is cut into pieces instead (a run of letters or digits counts one piece for every "
        "four characters, any other visible character one piece, white space none) and the "
        f"pieces are divided by {PIECES_PER_TOKEN:g} (`embed.tokens`). That number was measured "
        "on 120 real chunks that the service counted (`eval/token_calibration.json`); on a "
        "second sample of 80 chunks, predicted from the first, the total was off by under 1%; a "
        "single request of four chunks was between 9% too low and 26% too high. Requests are "
        "sized by a cautious "
        f"count, pieces divided by {BUDGET_PIECES_PER_TOKEN:g}, which for this repository comes to "
        f"{number(e.tokens_cautious)} tokens ({percent(e.tokens_cautious - e.tokens, e.tokens)} "
        "more).\n\n"
        "## Tokens per chunk\n\n"
        f"Mean {e.mean:.0f}, median {e.median:.0f}, 95th percentile {number(e.p95)} tokens.\n\n"
        + table(["Chunks of", "Chunks", "Tokens", "Share"], groups)
        + "\n\n"
        + table(["Kind", "Chunks", "Tokens", "Share"], kinds)
        + "\n\nThe largest chunks:\n\n"
        + table(["Chunk", "Tokens"], largest)
        + "\n\n## Time under the rate limits\n\n"
        "Requests carry at most 128 chunks and the smaller of 100,000 tokens and the tokens a "
        "minute (`embed.batching`). The time is the larger of the requests and the tokens the "
        "limits allow, with no retries and nothing else running.\n\n"
        + table(["Account", "Limits (requests / tokens a minute)", "Requests", "Time"], plans)
        + f"\n\n{_free_note(e.model)}\n\n"
        "## Reproducing the numbers\n\n"
        "With the pinned clone in `data/repos/fastapi` (see the README):\n\n"
        "```bash\nuv run python -m coderag embed-estimate --output reports/embedding.md\n```\n\n"
        "The command reads and chunks the repository, makes no request and rewrites this file; "
        "`tests/test_embed_estimate.py` fails when the file no longer matches what it prints.\n"
    )


def _free_note(model: str) -> str:
    free = FREE_TOKENS.get(model)
    if free is None:
        return (
            f"`{model}` has no free tokens, so the cost above is a real charge: the list "
            "price of the tokens. The exact amount is on the provider's dashboard."
        )
    return (
        f"The first {free // 1_000_000} million tokens of `{model}` are free for every account, so "
        "the cost above is what the tokens would cost without them: an index of this size is "
        "inside the free tokens. The exact amount is on the provider's dashboard."
    )


def _price_note(model: str) -> str:
    price = PRICE_PER_MILLION_TOKENS_USD.get(model)
    return "no price known for this model" if price is None else f"${price:.2f} per million tokens"
