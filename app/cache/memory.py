"""Caché en memoria con TTL, usada cuando no hay Redis."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from app.cache.base import Cache


class MemoryCache(Cache):
    """Diccionario con expiración perezosa y límite de entradas."""

    def __init__(
        self,
        *,
        max_entries: int = 2048,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._data: dict[str, tuple[float, bytes]] = {}
        self._lock = asyncio.Lock()
        self._max_entries = max_entries
        self._clock = clock

    async def get(self, key: str) -> bytes | None:
        async with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= self._clock():
                del self._data[key]
                return None
            return value

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        if ttl <= 0:
            return
        async with self._lock:
            if len(self._data) >= self._max_entries:
                self._evict_expired()
            if len(self._data) >= self._max_entries:
                oldest = min(self._data, key=lambda k: self._data[k][0])
                del self._data[oldest]
            self._data[key] = (self._clock() + ttl, value)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._data.pop(key, None)

    def _evict_expired(self) -> None:
        now = self._clock()
        expired = [
            key for key, (expires_at, _) in self._data.items() if expires_at <= now
        ]
        for key in expired:
            del self._data[key]
