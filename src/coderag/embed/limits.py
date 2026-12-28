"""Staying under the rate limit, and waiting before a retry (decisions E9 and E10).

`RateLimiter` keeps the requests of the last 60 seconds (their count and their tokens) and makes
a new request wait until it fits under both limits. Threads may share one (the service embeds
queries of several requests at once); they sleep without holding each other up. The clock and the
sleep are parameters, so tests do not wait. `backoff_delay` is the exponential wait between two
tries of a failed request.
"""

import random
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

WINDOW_SECONDS = 60.0
# On a limit this low the requests are spread evenly (decision G19): the service refused the
# fourth request of a burst for ~35 s, a sliding minute is not what it counts.
SPREAD_UP_TO_RPM = 60


@dataclass
class Reservation:
    """The room one request took in the window; `settle` replaces the estimate by the real count."""

    at: float
    tokens: int

    def settle(self, tokens: int) -> None:
        self.tokens = tokens


class RateLimiter:
    def __init__(
        self,
        requests_per_minute: int,
        tokens_per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if requests_per_minute <= 0 or tokens_per_minute <= 0:
            raise ValueError("the limits must be positive")
        self._requests = requests_per_minute
        self._tokens = tokens_per_minute
        self._clock = clock
        self._sleep = sleep
        self._window: deque[Reservation] = deque()
        self._last: float | None = None  # when the latest request was let through
        self._lock = threading.Lock()  # guards the window; never held while sleeping
        self.waited = 0.0  # seconds spent waiting for room, for the logs

    @property
    def tokens_per_minute(self) -> int:
        return self._tokens

    @property
    def requests_per_minute(self) -> int:
        return self._requests

    def lower(
        self, requests_per_minute: int | None = None, tokens_per_minute: int | None = None
    ) -> bool:
        """Follow limits the service stated, if they are lower than the ones in use.

        Returns True when a limit changed. A limit is never raised this way: a higher number
        in a message is not a reason to send more.
        """
        changed = False
        if requests_per_minute is not None and 0 < requests_per_minute < self._requests:
            self._requests, changed = requests_per_minute, True
        if tokens_per_minute is not None and 0 < tokens_per_minute < self._tokens:
            self._tokens, changed = tokens_per_minute, True
        return changed

    def acquire(self, tokens: int) -> Reservation:
        """Wait until a request of about `tokens` tokens fits, then take its room."""
        while True:
            with self._lock:
                now = self._clock()
                while self._window and now - self._window[0].at >= WINDOW_SECONDS:
                    self._window.popleft()
                used = sum(r.tokens for r in self._window)
                fits = len(self._window) < self._requests and (
                    not self._window or used + tokens <= self._tokens
                )
                gap = self._gap_wait(now)
                if fits and gap <= 0:
                    reservation = Reservation(at=now, tokens=tokens)
                    self._window.append(reservation)
                    self._last = now
                    return reservation
                wait = max(
                    self._window[0].at + WINDOW_SECONDS - now if not fits else 0.0,
                    gap,
                )
                self.waited += wait
            self._sleep(wait)

    def _gap_wait(self, now: float) -> float:
        """Seconds still to wait to keep the requests evenly spread (only on a low limit)."""
        if self._last is None or self._requests > SPREAD_UP_TO_RPM:
            return 0.0
        return self._last + WINDOW_SECONDS / self._requests - now


def backoff_delay(
    attempt: int,
    base: float = 1.0,
    cap: float = 60.0,
    rng: Callable[[], float] = random.random,
) -> float:
    """Seconds to wait before retry number `attempt` (0 for the first retry).

    Doubles each time up to `cap`; the wait is between half of that and all of it (a random
    part), so that several clients do not come back at the same moment.
    """
    ceiling = min(cap, base * 2**attempt)
    return ceiling / 2 + rng() * ceiling / 2
