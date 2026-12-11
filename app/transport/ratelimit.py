"""Rate-limit por dominio con token bucket."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit


class TokenBucket:
    """Cubos de fichas con recarga continua."""

    def __init__(
        self,
        *,
        rate: float,
        capacity: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate debe ser > 0")
        if capacity < 1:
            raise ValueError("capacity debe ser >= 1")
        self._rate = rate
        self._capacity = float(capacity)
        self._tokens = float(capacity)
        self._updated = clock()
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: float = 1.0) -> None:
        """Espera hasta poder consumir `tokens` fichas."""
        if tokens > self._capacity:
            raise ValueError("tokens mayor que la capacidad del cubo")
        while True:
            async with self._lock:
                now = self._clock()
                elapsed = now - self._updated
                if elapsed > 0:
                    self._tokens = min(
                        self._capacity, self._tokens + elapsed * self._rate
                    )
                    self._updated = now
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait = (tokens - self._tokens) / self._rate
            await self._sleep(wait)


class DomainRateLimiter:
    """Un cubo por hostname, creado bajo demanda."""

    def __init__(
        self,
        *,
        rate: float = 4.0,
        burst: int = 8,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._rate = rate
        self._burst = burst
        self._clock = clock
        self._sleep = sleep
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, url: str) -> None:
        """Consume una ficha del dominio de `url`."""
        domain = urlsplit(url).netloc or url
        bucket = await self._bucket_for(domain)
        await bucket.acquire()

    async def _bucket_for(self, domain: str) -> TokenBucket:
        async with self._lock:
            bucket = self._buckets.get(domain)
            if bucket is None:
                bucket = TokenBucket(
                    rate=self._rate,
                    capacity=self._burst,
                    clock=self._clock,
                    sleep=self._sleep,
                )
                self._buckets[domain] = bucket
            return bucket
