"""Caché de cookies anti-bot por dominio."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.cache.base import Cache

MIN_TTL = 30 * 60
MAX_TTL = 2 * 60 * 60


@dataclass(frozen=True, slots=True)
class DomainCookies:
    """Cookies y user-agent con los que se resolvió el reto."""

    cookies: dict[str, str] = field(default_factory=dict)
    user_agent: str = ""


class CookieStore:
    """Guarda `cf_clearance` y compañía para no resolver dos veces el mismo dominio."""

    def __init__(
        self, cache: Cache, *, ttl: int = 60 * 60, prefix: str = "cookies:"
    ) -> None:
        self._cache = cache
        self._ttl = min(max(ttl, MIN_TTL), MAX_TTL)
        self._prefix = prefix

    async def get(self, domain: str) -> DomainCookies | None:
        """Cookies cacheadas del dominio, si siguen vivas."""
        data = await self._cache.get_json(f"{self._prefix}{domain}")
        if not isinstance(data, dict):
            return None
        cookies = data.get("cookies")
        if not isinstance(cookies, dict):
            return None
        return DomainCookies(
            cookies={str(k): str(v) for k, v in cookies.items()},
            user_agent=str(data.get("userAgent", "")),
        )

    async def set(self, domain: str, cookies: dict[str, str], user_agent: str) -> None:
        """Guarda el resultado de un reto resuelto."""
        if not cookies:
            return
        await self._cache.set_json(
            f"{self._prefix}{domain}",
            {"cookies": cookies, "userAgent": user_agent},
            self._ttl,
        )

    async def invalidate(self, domain: str) -> None:
        """Olvida las cookies del dominio (retos caducados o inválidos)."""
        await self._cache.delete(f"{self._prefix}{domain}")
