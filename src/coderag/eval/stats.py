"""The few statistics the judge checks need, without a dependency (S17)."""

import random
from collections.abc import Sequence
from dataclasses import dataclass


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _ranks(values: Sequence[float]) -> list[float]:
    """Ranks from 1, ties sharing the mean of their positions."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        for index in order[position : end + 1]:
            ranks[index] = (position + end) / 2 + 1
        position = end + 1
    return ranks


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Rank correlation; None when a series does not vary (or there are fewer than 3 pairs)."""
    if len(x) != len(y):
        raise ValueError("the series differ in length")
    if len(x) < 3:
        return None
    rx, ry = _ranks(x), _ranks(y)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    if sxx == 0 or syy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True)) / (sxx * syy) ** 0.5


def weighted_kappa(a: Sequence[int], b: Sequence[int], low: int = 1, high: int = 5) -> float | None:
    """Cohen's kappa with quadratic weights: agreement beyond chance, near scores count as near.
    None when chance agreement is perfect (one score only)."""
    if len(a) != len(b):
        raise ValueError("the series differ in length")
    n, levels = len(a), high - low + 1
    if n == 0:
        return None
    observed = [[0.0] * levels for _ in range(levels)]
    for x, y in zip(a, b, strict=True):
        observed[x - low][y - low] += 1
    row = [sum(r) for r in observed]
    column = [sum(observed[i][j] for i in range(levels)) for j in range(levels)]
    numerator = denominator = 0.0
    for i in range(levels):
        for j in range(levels):
            weight = (i - j) ** 2 / (levels - 1) ** 2
            numerator += weight * observed[i][j]
            denominator += weight * row[i] * column[j] / n
    if denominator == 0:
        return None
    return 1 - numerator / denominator


@dataclass(frozen=True, slots=True)
class Difference:
    """The paired difference of two series measured on the same questions."""

    pairs: int
    mean: float  # of after - before
    low: float  # bootstrap interval of the mean
    high: float
    better: int  # pairs where after is higher
    worse: int


def paired_difference(
    before: Sequence[float],
    after: Sequence[float],
    *,
    resamples: int = 10_000,
    confidence: float = 0.95,
    seed: int = 0,
) -> Difference | None:
    """How much `after` is above `before`, with a percentile bootstrap interval over the pairs.

    The seed is fixed, so the same series give the same interval. None when there are no pairs.
    """
    if len(before) != len(after):
        raise ValueError("the series differ in length")
    if not before:
        return None
    diffs = [b - a for a, b in zip(before, after, strict=True)]
    n = len(diffs)
    chooser = random.Random(seed)
    means = sorted(sum(chooser.choices(diffs, k=n)) / n for _ in range(resamples))
    tail = (1 - confidence) / 2
    return Difference(
        pairs=n,
        mean=sum(diffs) / n,
        low=means[int(tail * (resamples - 1))],
        high=means[int(round((1 - tail) * (resamples - 1)))],
        better=sum(d > 0 for d in diffs),
        worse=sum(d < 0 for d in diffs),
    )


@dataclass(frozen=True, slots=True)
class Agreement:
    pairs: int
    exact: float  # share of pairs with the same score
    within_one: float  # share that differ by at most 1
    mean_abs_diff: float
    kappa: float | None  # quadratic weighted
    rho: float | None  # Spearman


def agreement(a: Sequence[int], b: Sequence[int]) -> Agreement | None:
    if len(a) != len(b):
        raise ValueError("the series differ in length")
    if not a:
        return None
    diffs = [abs(x - y) for x, y in zip(a, b, strict=True)]
    return Agreement(
        pairs=len(a),
        exact=sum(d == 0 for d in diffs) / len(a),
        within_one=sum(d <= 1 for d in diffs) / len(a),
        mean_abs_diff=sum(diffs) / len(a),
        kappa=weighted_kappa(a, b),
        rho=spearman(a, b),
    )
