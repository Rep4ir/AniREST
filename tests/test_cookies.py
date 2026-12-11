"""Caché de cookies por dominio con TTL acotado."""

import pytest

from app.cache.memory import MemoryCache
from app.transport.cookies import MAX_TTL, CookieStore, DomainCookies
from tests.helpers import FakeClock


class SpyCache(MemoryCache):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__(clock=clock)
        self.ttls: list[int] = []

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        self.ttls.append(ttl)
        await super().set(key, value, ttl)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.mark.asyncio
async def test_roundtrip(clock: FakeClock) -> None:
    store = CookieStore(MemoryCache(clock=clock))
    await store.set("a.test", {"cf_clearance": "abc"}, "UA/1")

    cached = await store.get("a.test")
    assert cached == DomainCookies(cookies={"cf_clearance": "abc"}, user_agent="UA/1")
    assert await store.get("b.test") is None


@pytest.mark.asyncio
async def test_expires_after_ttl(clock: FakeClock) -> None:
    store = CookieStore(MemoryCache(clock=clock), ttl=1800)
    await store.set("a.test", {"cf_clearance": "abc"}, "UA/1")
    clock.advance(1799)
    assert await store.get("a.test") is not None
    clock.advance(2)
    assert await store.get("a.test") is None


@pytest.mark.asyncio
async def test_ttl_is_clamped(clock: FakeClock) -> None:
    low = SpyCache(clock)
    await CookieStore(low, ttl=60).set("a.test", {"c": "1"}, "UA")
    assert low.ttls == [1800]

    high = SpyCache(clock)
    await CookieStore(high, ttl=86_400).set("a.test", {"c": "1"}, "UA")
    assert high.ttls == [MAX_TTL]


@pytest.mark.asyncio
async def test_empty_cookies_not_stored(clock: FakeClock) -> None:
    store = CookieStore(MemoryCache(clock=clock))
    await store.set("a.test", {}, "UA")
    assert await store.get("a.test") is None


@pytest.mark.asyncio
async def test_invalidate(clock: FakeClock) -> None:
    store = CookieStore(MemoryCache(clock=clock))
    await store.set("a.test", {"c": "1"}, "UA")
    await store.invalidate("a.test")
    assert await store.get("a.test") is None


@pytest.mark.asyncio
async def test_corrupted_payload_ignored(clock: FakeClock) -> None:
    cache = MemoryCache(clock=clock)
    await cache.set_json("cookies:a.test", {"cookies": "nope"}, ttl=60)
    assert await CookieStore(cache).get("a.test") is None
