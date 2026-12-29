"""Embeddings from Voyage AI over HTTP (decisions E1, E8 to E12).

One `embed_documents` or `embed_query` call is cut into requests (`batching`), each request waits
for room under the rate limit (`limits`) and is tried again after a failure that may pass (429
and 5xx statuses, connection errors). Documents are sent with `input_type="document"` and
queries with `input_type="query"`: the service puts a different instruction in front of each.

The API key is only ever put into the `Authorization` header of a request. It is not in the
repr, in an error message or in a log line; messages that quote the service are scrubbed of it.
"""

import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from coderag.config import Settings, require
from coderag.embed.base import EmbeddingError, EmbedStats, count_tokens
from coderag.embed.batching import DEFAULT_MAX_TEXTS, DEFAULT_MAX_TOKENS, batch_end
from coderag.embed.limits import RateLimiter, backoff_delay
from coderag.embed.pricing import estimate_cost, format_cost
from coderag.embed.tokens import budget_tokens

log = logging.getLogger("coderag.embed")

API_URL = "https://api.voyageai.com/v1/embeddings"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRY_AFTER = 120.0  # seconds; a longer wish of the service is not followed
# One request may take at most this part of a minute's tokens (decision G18). Measured on an
# account of 10K tokens a minute: a request of ~6.7K tokens passed, one estimated at 8.3K was
# refused with a 429 on an empty window, so the allowance is not simply spendable in one request.
REQUESTS_PER_WINDOW = 3
_RPM = re.compile(r"(\d[\d,]*)\s*RPM", re.IGNORECASE)
_TPM = re.compile(r"(\d[\d,]*)\s*([KM]?)\s*TPM", re.IGNORECASE)
# The output sizes a model accepts, for the models that are known.
OUTPUT_DIMENSIONS: dict[str, tuple[int, ...]] = {"voyage-code-3": (256, 512, 1024, 2048)}


class _Resize(Exception):
    """The service stated lower limits and the batch in hand no longer fits: cut it again."""


class VoyageEmbedder:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = "voyage-4",
        dim: int = 1024,
        rate_limiter: RateLimiter | None = None,
        max_retries: int = 6,
        max_batch_texts: int = DEFAULT_MAX_TEXTS,
        max_batch_tokens: int = DEFAULT_MAX_TOKENS,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("the API key is empty")
        allowed = OUTPUT_DIMENSIONS.get(model)
        if allowed is not None and dim not in allowed:
            raise ValueError(f"{model} gives {', '.join(map(str, allowed))} numbers, not {dim}")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._api_key = api_key
        self._model = model
        self._dim = dim
        self._limiter = rate_limiter or RateLimiter(3, 10_000)
        self._max_retries = max_retries
        self._max_batch_texts = max_batch_texts
        self._max_batch_tokens = max_batch_tokens
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)
        self._sleep = sleep
        self._stats = EmbedStats()

    @classmethod
    def from_settings(cls, settings: Settings | None = None, **options: Any) -> "VoyageEmbedder":
        """An embedder configured from the settings; fails clearly when the key is missing."""
        settings = settings or Settings()
        key = require(settings.voyage_api_key, "VOYAGE_API_KEY")
        if options.get("rate_limiter") is None:  # embedders that run side by side share one
            options["rate_limiter"] = RateLimiter(
                settings.voyage_requests_per_minute, settings.voyage_tokens_per_minute
            )
        return cls(
            key,
            model=settings.voyage_model,
            dim=settings.embedding_dim,
            max_retries=settings.voyage_max_retries,
            **options,
        )

    def __repr__(self) -> str:
        return f"VoyageEmbedder(model={self._model!r}, dim={self._dim})"

    def __enter__(self) -> "VoyageEmbedder":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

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
        return self._embed(list(texts), "document")

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "query")[0]

    # --- one call -------------------------------------------------------------------------

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        for position, text in enumerate(texts):
            if not text.strip():
                raise EmbeddingError(f"text {position} is empty; the service rejects empty texts")
        started = time.monotonic()
        before = (self._stats.tokens, self._stats.requests, self._stats.retries)
        vectors: list[list[float]] = []
        start = 0
        while start < len(texts):
            # The budget is read again for each request: a 429 may have lowered the limits.
            budget = min(
                self._max_batch_tokens, self._limiter.tokens_per_minute // REQUESTS_PER_WINDOW
            )
            end = batch_end(texts, start, budget_tokens, self._max_batch_texts, budget)
            try:
                vectors += self._request(texts[start:end], input_type)
            except _Resize:
                continue  # the same texts, in a smaller batch
            start = end
        self._stats.calls += 1
        self._stats.texts += len(texts)
        tokens = self._stats.tokens - before[0]
        if texts:
            log.info(
                "embedded %d %s text(s) with %s: %d token(s), about %s, %d request(s), "
                "%d retries, %.1f s",
                len(texts),
                input_type,
                self._model,
                tokens,
                format_cost(estimate_cost(self._model, tokens)),
                self._stats.requests - before[1],
                self._stats.retries - before[2],
                time.monotonic() - started,
            )
        return vectors

    # --- one request, tried until it works or the tries are used up -----------------------

    def _request(self, batch: list[str], input_type: str) -> list[list[float]]:
        body = {
            "input": batch,
            "model": self._model,
            "input_type": input_type,
            "truncation": True,
            "output_dimension": self._dim,
            "output_dtype": "float",
        }
        estimate = sum(budget_tokens(text) for text in batch)
        for attempt in range(self._max_retries + 1):
            reservation = self._limiter.acquire(estimate)
            problem, retry_after = "", None
            try:
                response = self._client.post(
                    API_URL, json=body, headers={"Authorization": f"Bearer {self._api_key}"}
                )
            except httpx.TransportError as error:
                reservation.settle(0)
                problem = f"{type(error).__name__} (no answer)"
            else:
                if response.status_code == 200:
                    return self._parse(response, batch, reservation.settle)
                reservation.settle(0)  # a refused request used no tokens: free its room
                if response.status_code not in RETRY_STATUSES:
                    raise EmbeddingError(self._failure(response))
                problem = self._failure(response)
                retry_after = _retry_after(response)
                if response.status_code == 429 and self._follow_stated_limits(response):
                    if len(batch) > 1 and estimate > self._limiter.tokens_per_minute:
                        raise _Resize
            if attempt == self._max_retries:
                tries = attempt + 1
                raise EmbeddingError(f"{problem}; gave up after {tries} tries", transient=True)
            delay = retry_after if retry_after is not None else backoff_delay(attempt)
            log.warning("%s; trying again in %.1f s", problem, delay)
            self._stats.retries += 1
            self._sleep(delay)
        raise AssertionError("unreachable")  # the loop returns or raises

    def _parse(
        self, response: httpx.Response, batch: list[str], settle: Callable[[int], None]
    ) -> list[list[float]]:
        try:
            payload = response.json()
            rows = sorted(payload["data"], key=lambda row: row["index"])
            vectors = [row["embedding"] for row in rows]
            tokens = int(payload["usage"]["total_tokens"])
        except (ValueError, KeyError, TypeError) as error:
            raise EmbeddingError(
                f"unexpected answer of the service ({type(error).__name__})"
            ) from None
        if len(vectors) != len(batch):
            raise EmbeddingError(f"{len(vectors)} vectors for {len(batch)} texts")
        for vector in vectors:
            if len(vector) != self._dim:
                raise EmbeddingError(f"a vector has {len(vector)} numbers, expected {self._dim}")
        settle(tokens)
        self._stats.requests += 1
        self._stats.tokens += tokens
        count_tokens(tokens)
        log.debug("request of %d text(s): %d token(s)", len(batch), tokens)
        return vectors

    def _follow_stated_limits(self, response: httpx.Response) -> bool:
        """Lower our limits to those a 429 message states ("3 RPM and 10K TPM"); True if lowered."""
        requests, tokens = _stated_limits(self._detail(response))
        if not self._limiter.lower(requests, tokens):
            return False
        log.warning(
            "the service states lower limits; following them: %d requests and %d tokens a minute",
            self._limiter.requests_per_minute,
            self._limiter.tokens_per_minute,
        )
        return True

    @staticmethod
    def _detail(response: httpx.Response) -> str:
        """What the service says about an error, as text (empty if it says nothing usable)."""
        try:
            body = response.json()
            return str(body.get("detail") or body.get("message") or "")
        except (ValueError, AttributeError):
            return ""

    def _failure(self, response: httpx.Response) -> str:
        """A one-line description of an error answer, without the key."""
        detail = self._detail(response)
        text = f"Voyage API error {response.status_code}"
        if response.status_code == 401:
            text += " (check VOYAGE_API_KEY)"
        if detail:
            text += f": {detail[:300]}"
        return text.replace(self._api_key, "***")


def _stated_limits(message: str) -> tuple[int | None, int | None]:
    """The requests and tokens a minute that a rate limit message states, as (rpm, tpm)."""
    rpm = _RPM.search(message)
    tpm = _TPM.search(message)
    factor = {"": 1, "K": 1_000, "M": 1_000_000}
    return (
        int(rpm.group(1).replace(",", "")) if rpm else None,
        int(tpm.group(1).replace(",", "")) * factor[tpm.group(2).upper()] if tpm else None,
    )


def _retry_after(response: httpx.Response) -> float | None:
    """The wait the service asked for in seconds, if it asked and the number makes sense."""
    try:
        seconds = float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None
    return min(max(seconds, 0.0), MAX_RETRY_AFTER)
