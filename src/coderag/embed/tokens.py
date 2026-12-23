"""A token estimate for embedding texts, without calling anything (decision E5).

The model's own tokenizer is not shipped with this project, and counting through the API costs a
request. The estimate is the UTF-8 size divided by a fixed number of bytes per token; the number
was measured on real chunks (see the sprint 07 notes) and is meant to be a little too high, so
that batches stay under the limits and the cost is not understated.
"""

import math

BYTES_PER_TOKEN = 3.0


def estimate_tokens(text: str) -> int:
    """About how many tokens the model counts in text (at least 1 for a non-empty text)."""
    size = len(text.encode("utf-8"))
    return math.ceil(size / BYTES_PER_TOKEN) if size else 0
