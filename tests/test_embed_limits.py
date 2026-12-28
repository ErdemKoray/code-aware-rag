import threading

import pytest

from coderag.embed.limits import RateLimiter, backoff_delay


class Clock:
    """A fake time: sleeping moves it forward."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def limiter(clock: Clock, rpm: int = 3, tpm: int = 1000) -> RateLimiter:
    return RateLimiter(rpm, tpm, clock=clock, sleep=clock.sleep)


def test_requests_under_both_limits_do_not_wait():
    clock = Clock()
    rate = limiter(clock, rpm=100)

    for _ in range(3):
        rate.acquire(100)

    assert clock.sleeps == []
    assert rate.waited == 0


def test_on_a_low_limit_the_requests_are_spread_evenly():
    # G19: the service refused the fourth request of a burst for ~35 s, so a burst of three
    # (which a sliding minute would allow) is spaced out: one request every 20 s at 3 a minute.
    clock = Clock()
    rate = limiter(clock, rpm=3)

    for _ in range(3):
        rate.acquire(100)

    assert clock.sleeps == [20.0, 20.0]
    assert rate.waited == 40.0


def test_a_limit_lowered_to_a_low_one_spreads_the_next_requests():
    clock = Clock()
    rate = limiter(clock, rpm=2_000, tpm=3_000_000)
    rate.acquire(10)
    rate.lower(requests_per_minute=3)

    rate.acquire(10)

    assert clock.sleeps == [20.0]


def test_a_request_after_the_gap_does_not_wait():
    clock = Clock()
    rate = limiter(clock, rpm=3)
    rate.acquire(10)
    clock.now += 25

    rate.acquire(10)

    assert clock.sleeps == []


def test_the_request_over_the_count_waits_until_the_oldest_leaves_the_window(monkeypatch):
    monkeypatch.setattr("coderag.embed.limits.SPREAD_UP_TO_RPM", 0)  # the count alone
    clock = Clock()
    rate = limiter(clock)
    for _ in range(3):
        rate.acquire(10)
        clock.now += 5  # the first request is at 1000, the next at 1005 and 1010

    rate.acquire(10)

    assert clock.sleeps == [45.0]  # until 1060, a minute after the first
    assert rate.waited == 45.0


def test_the_request_over_the_token_limit_waits():
    clock = Clock()
    rate = limiter(clock, rpm=100, tpm=1000)
    rate.acquire(600)
    clock.now += 10

    rate.acquire(600)  # 1 200 in a minute: must wait for the first to leave

    assert clock.sleeps == [50.0]


def test_after_the_window_passes_nothing_waits():
    clock = Clock()
    rate = limiter(clock, rpm=1)
    rate.acquire(10)
    clock.now += 60

    rate.acquire(10)

    assert clock.sleeps == []


def test_a_request_alone_over_the_token_limit_is_let_through():
    clock = Clock()

    limiter(clock, tpm=1000).acquire(5000)

    assert clock.sleeps == []


def test_settling_replaces_the_estimate_by_the_real_count():
    clock = Clock()
    rate = limiter(clock, rpm=100, tpm=1000)
    first = rate.acquire(900)
    first.settle(100)

    rate.acquire(800)  # fits only because the first one really used 100

    assert clock.sleeps == []


def test_it_waits_more_than_once_when_one_gap_is_not_enough():
    clock = Clock()
    rate = limiter(clock, rpm=100, tpm=1000)
    rate.acquire(500)
    clock.now += 20
    rate.acquire(500)
    clock.now += 20

    rate.acquire(900)  # needs both earlier requests gone: until 1060, then 1080

    assert clock.sleeps == [20.0, 20.0]


def test_limits_can_only_be_lowered_to_what_the_service_states():
    rate = limiter(Clock(), rpm=2000, tpm=3_000_000)

    assert rate.lower(3, 10_000) is True
    assert (rate.requests_per_minute, rate.tokens_per_minute) == (3, 10_000)
    assert rate.lower(2000, 3_000_000) is False  # never raised
    assert rate.lower(None, None) is False
    assert rate.lower(0, -5) is False  # numbers that make no sense
    assert (rate.requests_per_minute, rate.tokens_per_minute) == (3, 10_000)
    assert rate.lower(tokens_per_minute=5_000) is True
    assert (rate.requests_per_minute, rate.tokens_per_minute) == (3, 5_000)


def test_lowered_limits_apply_to_the_next_request():
    clock = Clock()
    rate = limiter(clock, rpm=100, tpm=1_000_000)
    rate.acquire(10)
    rate.lower(requests_per_minute=1)

    rate.acquire(10)

    assert clock.sleeps == [60.0]


@pytest.mark.parametrize("args", [(0, 10), (10, 0), (-1, 10)])
def test_limits_must_be_positive(args):
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(*args)


def test_backoff_doubles_up_to_the_cap():
    top = [backoff_delay(n, base=1.0, cap=10.0, rng=lambda: 1.0) for n in range(6)]
    bottom = [backoff_delay(n, base=1.0, cap=10.0, rng=lambda: 0.0) for n in range(6)]

    assert top == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]
    assert bottom == [0.5, 1.0, 2.0, 4.0, 5.0, 5.0]


def test_backoff_is_random_between_half_and_all_of_the_wait():
    delays = {backoff_delay(3) for _ in range(50)}

    assert len(delays) > 1
    assert all(4.0 <= d <= 8.0 for d in delays)


def test_threads_sharing_a_limiter_stay_under_its_limit():
    now = [0.0]
    limiter = RateLimiter(1000, 1_000_000, clock=lambda: now[0], sleep=lambda _s: None)

    threads = [
        threading.Thread(target=lambda: [limiter.acquire(10) for _ in range(100)]) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(limiter._window) == 800
