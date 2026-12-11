"""Selección de caché según configuración."""

from app.cache.base import Cache
from app.cache.memory import MemoryCache
from app.cache.redis_cache import RedisCache
from app.config import AppSettings


def create_cache(settings: AppSettings) -> Cache:
    """Redis si hay `REDIS_URL`; si no, memoria del proceso."""
    if settings.redis_url:
        return RedisCache.from_url(settings.redis_url)
    return MemoryCache()


__all__ = ["Cache", "MemoryCache", "RedisCache", "create_cache"]
