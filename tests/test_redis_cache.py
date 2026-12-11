"""RedisCache comparte la interfaz `Cache` (con fakeredis, sin servidor)."""

from __future__ import annotations

import pytest
from fakeredis import FakeAsyncRedis

from app.cache.redis_cache import RedisCache


@pytest.fixture
def client() -> FakeAsyncRedis:
    return FakeAsyncRedis(decode_responses=False)


@pytest.fixture
def cache(client: FakeAsyncRedis) -> RedisCache:
    return RedisCache(client)


@pytest.mark.asyncio
async def test_roundtrip_with_prefix(cache: RedisCache, client: FakeAsyncRedis) -> None:
    await cache.set("k", b"v", ttl=60)
    assert await cache.get("k") == b"v"
    assert await client.get("anirest:k") == b"v"


@pytest.mark.asyncio
async def test_ttl_applied(cache: RedisCache, client: FakeAsyncRedis) -> None:
    await cache.set("k", b"v", ttl=42)
    assert 0 < await client.ttl("anirest:k") <= 42


@pytest.mark.asyncio
async def test_missing_key_and_delete(cache: RedisCache) -> None:
    assert await cache.get("nope") is None
    await cache.set("k", b"v", ttl=30)
    await cache.delete("k")
    assert await cache.get("k") is None


@pytest.mark.asyncio
async def test_json_helpers(cache: RedisCache) -> None:
    await cache.set_json("k", [1, {"a": 2}], ttl=30)
    assert await cache.get_json("k") == [1, {"a": 2}]
