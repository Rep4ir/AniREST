"""Token bucket por dominio con reloj simulado."""

from __future__ import annotations

import pytest

from app.transport.ratelimit import DomainRateLimiter, TokenBucket
from tests.helpers import FakeClock


class FakeSleep:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.clock.advance(seconds)


@pytest.mark.asyncio
async def test_burst_then_wait() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    bucket = TokenBucket(rate=2.0, capacity=2, clock=clock, sleep=sleep)

    await bucket.acquire()
    await bucket.acquire()
    assert sleep.waits == []

    await bucket.acquire()
    assert sleep.waits == [0.5]


@pytest.mark.asyncio
async def test_refill_over_time() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    bucket = TokenBucket(rate=1.0, capacity=1, clock=clock, sleep=sleep)

    await bucket.acquire()
    clock.advance(10)
    await bucket.acquire()
    assert sleep.waits == []


@pytest.mark.asyncio
async def test_limiter_is_per_domain() -> None:
    clock = FakeClock()
    sleep = FakeSleep(clock)
    limiter = DomainRateLimiter(rate=1.0, burst=1, clock=clock, sleep=sleep)

    await limiter.acquire("https://a.test/x")
    await limiter.acquire("https://b.test/x")
    assert sleep.waits == []

    await limiter.acquire("https://a.test/y")
    assert sleep.waits == [1.0]


def test_invalid_configuration() -> None:
    with pytest.raises(ValueError):
        TokenBucket(rate=0, capacity=1)
    with pytest.raises(ValueError):
        TokenBucket(rate=1, capacity=0)
