"""An embedder that needs no network and no key, for tests and offline runs (decision E7).

It is deterministic: the same text always gives the same vector, on any machine and Python
version. The vector is the sum of one fixed pseudo-random vector per word, so texts that share
words are closer than texts that do not, which is enough to test a search end to end. A query and
a document of the same text differ a little, as with the real model. Every call is counted.
"""

import hashlib
import math
import re
import struct
from collections.abc import Sequence

from coderag.embed.base import EmbedStats, count_tokens
from coderag.embed.tokens import estimate_tokens

_WORD = re.compile(r"\w+")
_QUERY_WEIGHT = 0.5  # how far a query is moved from the same text as a document


def _vector(key: str, dim: int) -> list[float]:
    """A fixed pseudo-random vector of dim numbers in [-1, 1) for a key."""
    raw = hashlib.shake_256(key.encode("utf-8")).digest(4 * dim)
    return [value / 2**31 - 1 for value in struct.unpack(f"<{dim}I", raw)]


class FakeEmbedder:
    def __init__(self, dim: int = 16, model: str = "fake-embedder") -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self._dim = dim
        self._model = model
        self._stats = EmbedStats()

    @property
    def model(self) -> str:
        return self._model

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def stats(self) -> EmbedStats:
        return self._stats

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self._count(texts)
        return [self._embed(text, "document") for text in texts]

    def embed_query(self, text: str) -> list[float]:
        self._count([text])
        return self._embed(text, "query")

    def _count(self, texts: Sequence[str]) -> None:
        self._stats.calls += 1
        self._stats.requests += 1 if texts else 0
        self._stats.texts += len(texts)
        tokens = sum(estimate_tokens(text) for text in texts)
        self._stats.tokens += tokens
        count_tokens(tokens)

    def _embed(self, text: str, input_type: str) -> list[float]:
        total = [0.0] * self._dim
        for word in _WORD.findall(text.lower()):
            for i, value in enumerate(_vector(f"word:{word}", self._dim)):
                total[i] += value
        if input_type == "query":
            for i, value in enumerate(_vector("input_type:query", self._dim)):
                total[i] += _QUERY_WEIGHT * value
        if not any(total):  # a text without words
            total = _vector(f"empty:{input_type}", self._dim)
        norm = math.sqrt(sum(value * value for value in total))
        return [value / norm for value in total]
