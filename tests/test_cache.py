"""Caché en memoria: TTL, borrado y serialización JSON."""

import pytest

from app.cache.memory import MemoryCache
from tests.helpers import FakeClock


@pytest.mark.asyncio
async def test_set_get_roundtrip() -> None:
    cache = MemoryCache()
    await cache.set("k", b"v", ttl=60)
    assert await cache.get("k") == b"v"


@pytest.mark.asyncio
async def test_value_expires() -> None:
    clock = FakeClock()
    cache = MemoryCache(clock=clock)
    await cache.set("k", b"v", ttl=10)
    clock.advance(10)
    assert await cache.get("k") is None


@pytest.mark.asyncio
async def test_delete_and_missing_key() -> None:
    cache = MemoryCache()
    assert await cache.get("missing") is None
    await cache.set("k", b"v", ttl=60)
    await cache.delete("k")
    assert await cache.get("k") is None


@pytest.mark.asyncio
async def test_json_helpers() -> None:
    cache = MemoryCache()
    await cache.set_json("k", {"a": [1, 2]}, ttl=60)
    assert await cache.get_json("k") == {"a": [1, 2]}
    assert await cache.get_json("other") is None


@pytest.mark.asyncio
async def test_zero_ttl_does_not_store() -> None:
    cache = MemoryCache()
    await cache.set("k", b"v", ttl=0)
    assert await cache.get("k") is None


@pytest.mark.asyncio
async def test_evicts_when_full() -> None:
    clock = FakeClock()
    cache = MemoryCache(max_entries=2, clock=clock)
    await cache.set("a", b"1", ttl=60)
    clock.advance(1)
    await cache.set("b", b"2", ttl=60)
    clock.advance(1)
    await cache.set("c", b"3", ttl=60)
    assert await cache.get("a") is None
    assert await cache.get("c") == b"3"
