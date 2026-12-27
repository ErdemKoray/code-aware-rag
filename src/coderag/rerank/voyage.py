"""Reranking with Voyage AI over HTTP (S13, decisions M1 and M3).

One `rerank` call is one request: the query and the candidate texts go to `/v1/rerank` and one
score per candidate comes back. The service counts "the query's tokens times the number of
documents plus the tokens of all documents", so a longer list costs more than its share of
documents. The request waits for room under the rate limit and is tried again after a failure
that may pass (429 and 5xx statuses, connection errors), as the embedder's requests are.

The API key is only ever put into the `Authorization` header. It is not in the repr, in an error
message or in a log line.
"""

import logging
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from coderag.config import Settings, require
from coderag.embed.limits import RateLimiter, backoff_delay
from coderag.embed.tokens import budget_tokens
from coderag.embed.voyage import RETRY_STATUSES, _retry_after, _stated_limits
from coderag.rerank.base import Reranked, RerankError, RerankStats

log = logging.getLogger("coderag.rerank")

API_URL = "https://api.voyageai.com/v1/rerank"
# What one request may hold, from the service's documentation (rerank-3, rerank-2.5 and later).
MAX_DOCUMENTS = 1000
MAX_REQUEST_TOKENS = 600_000


class VoyageReranker:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = "rerank-3",
        rate_limiter: RateLimiter | None = None,
        max_retries: int = 6,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("the API key is empty")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        self._api_key = api_key
        self._model = model
        self._limiter = rate_limiter or RateLimiter(3, 10_000)
        self._max_retries = max_retries
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)
        self._sleep = sleep
        self._clock = clock
        self._stats = RerankStats()

    @classmethod
    def from_settings(cls, settings: Settings | None = None, **options: Any) -> "VoyageReranker":
        """A reranker configured from the settings; fails clearly when the key is missing."""
        settings = settings or Settings()
        key = require(settings.voyage_api_key, "VOYAGE_API_KEY")
        limiter = RateLimiter(
            min(settings.voyage_requests_per_minute, settings.rerank_requests_per_minute),
            min(settings.voyage_tokens_per_minute, settings.rerank_tokens_per_minute),
        )
        return cls(
            key,
            model=settings.rerank_model,
            rate_limiter=limiter,
            max_retries=settings.voyage_max_retries,
            **options,
        )

    def __repr__(self) -> str:
        return f"VoyageReranker(model={self._model!r})"

    def __enter__(self) -> "VoyageReranker":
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
    def stats(self) -> RerankStats:
        return self._stats

    def rerank(self, query: str, documents: Sequence[str]) -> Reranked:
        if not documents:
            return Reranked(scores=())
        if not query.strip():
            raise RerankError("the query is empty")
        for position, text in enumerate(documents):
            if not text.strip():
                raise RerankError(f"document {position} is empty; the service rejects empty texts")
        if len(documents) > MAX_DOCUMENTS:
            raise RerankError(f"{len(documents)} documents; one request holds {MAX_DOCUMENTS}")
        estimate = budget_tokens(query) * len(documents) + sum(budget_tokens(d) for d in documents)
        if estimate > MAX_REQUEST_TOKENS:
            raise RerankError(f"about {estimate} tokens; one request holds {MAX_REQUEST_TOKENS}")
        body = {
            "query": query,
            "documents": list(documents),
            "model": self._model,
            "truncation": True,
            "return_documents": False,
        }
        started = self._clock()
        scores, tokens = self._request(body, len(documents), estimate)
        seconds = self._clock() - started
        self._stats.calls += 1
        self._stats.documents += len(documents)
        log.info(
            "reranked %d document(s) with %s: %d token(s), %.2f s",
            len(documents),
            self._model,
            tokens,
            seconds,
        )
        return Reranked(scores=tuple(scores), tokens=tokens, seconds=seconds)

    # --- one request, tried until it works or the tries are used up -----------------------

    def _request(self, body: dict[str, Any], count: int, estimate: int) -> tuple[list[float], int]:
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
                    scores, tokens = self._parse(response, count)
                    reservation.settle(tokens)
                    self._stats.requests += 1
                    self._stats.tokens += tokens
                    return scores, tokens
                reservation.settle(0)  # a refused request used no tokens: free its room
                if response.status_code not in RETRY_STATUSES:
                    raise RerankError(self._failure(response))
                problem = self._failure(response)
                retry_after = _retry_after(response)
                if response.status_code == 429:
                    self._follow_stated_limits(response)
            if attempt == self._max_retries:
                raise RerankError(f"{problem}; gave up after {attempt + 1} tries")
            delay = retry_after if retry_after is not None else backoff_delay(attempt)
            log.warning("%s; trying again in %.1f s", problem, delay)
            self._stats.retries += 1
            self._sleep(delay)
        raise AssertionError("unreachable")  # the loop returns or raises

    @staticmethod
    def _parse(response: httpx.Response, count: int) -> tuple[list[float], int]:
        try:
            payload = response.json()
            scores: list[float | None] = [None] * count
            for row in payload["data"]:
                scores[int(row["index"])] = float(row["relevance_score"])
            tokens = int(payload["usage"]["total_tokens"])
        except (ValueError, KeyError, TypeError, IndexError) as error:
            raise RerankError(
                f"unexpected answer of the service ({type(error).__name__})"
            ) from None
        if any(score is None for score in scores):
            raise RerankError(f"the service scored {len(payload['data'])} of {count} documents")
        return [float(score) for score in scores if score is not None], tokens

    def _follow_stated_limits(self, response: httpx.Response) -> None:
        """Lower our limits to those a 429 message states ("3 RPM and 10K TPM")."""
        requests, tokens = _stated_limits(self._detail(response))
        if self._limiter.lower(requests, tokens):
            log.warning(
                "the service states lower limits; following them: %d requests and %d tokens "
                "a minute",
                self._limiter.requests_per_minute,
                self._limiter.tokens_per_minute,
            )

    @staticmethod
    def _detail(response: httpx.Response) -> str:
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
