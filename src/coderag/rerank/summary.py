"""What a run of reranked searches cost, for the run record (S13).

The seconds and tokens of a cached answer are those of the call that made it, so the latency of
a rerank is known on a run that sent nothing; `rerank_sent` and `rerank_tokens` say what this run
itself used.
"""

import math
import statistics
from collections.abc import Sequence

from coderag.rerank.cache import CachedReranker


def percentile(values: Sequence[float], share: float) -> float:
    """The nearest-rank percentile (share 0.95 is the p95) of a non-empty list."""
    ordered = sorted(values)
    return ordered[max(math.ceil(share * len(ordered)) - 1, 0)]


def rerank_run_settings(reranker: CachedReranker) -> dict[str, str | int | float]:
    """The numbers of a run's rerank calls as run settings (strings, integers and floats)."""
    calls = reranker.calls
    settings: dict[str, str | int | float] = {
        "rerank_calls": len(calls),
        "rerank_cached": reranker.cached,
        "rerank_sent": reranker.sent,
        "rerank_tokens": reranker.stats.tokens,
        "rerank_retries": reranker.stats.retries,
    }
    if calls:
        seconds = [call.seconds for call in calls]
        settings.update(
            {
                "rerank_call_tokens_mean": round(statistics.fmean(c.tokens for c in calls), 1),
                "rerank_call_tokens_total": sum(call.tokens for call in calls),
                "rerank_latency_p50_ms": round(statistics.median(seconds) * 1000, 1),
                "rerank_latency_p95_ms": round(percentile(seconds, 0.95) * 1000, 1),
                "rerank_latency_mean_ms": round(statistics.fmean(seconds) * 1000, 1),
            }
        )
    return settings
