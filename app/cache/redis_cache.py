"""Implementación de caché sobre Redis (redis.asyncio)."""

from __future__ import annotations

from typing import Any

from redis.asyncio import Redis

from app.cache.base import Cache


class RedisCache(Cache):
    """Caché compartida entre procesos; Redis vive fuera de la API."""

    def __init__(self, client: Redis, *, prefix: str = "anirest:") -> None:
        self._client = client
        self._prefix = prefix

    @classmethod
    def from_url(cls, url: str, *, prefix: str = "anirest:") -> RedisCache:
        """Crea el cliente a partir de una URL `redis://...`."""
        return cls(Redis.from_url(url, decode_responses=False), prefix=prefix)

    @property
    def client(self) -> Any:
        """Cliente subyacente, expuesto para tests y diagnóstico."""
        return self._client

    def _key(self, key: str) -> str:
        return f"{self._prefix}{key}"

    async def get(self, key: str) -> bytes | None:
        value = await self._client.get(self._key(key))
        if value is None:
            return None
        return bytes(value)

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        if ttl <= 0:
            return
        await self._client.set(self._key(key), value, ex=ttl)

    async def delete(self, key: str) -> None:
        await self._client.delete(self._key(key))

    async def close(self) -> None:
        await self._client.aclose()
