"""Sesión HTTP async sobre `curl_cffi`, con rate-limit, reintentos y anti-bot."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from curl_cffi.requests import AsyncSession
from curl_cffi.requests.errors import RequestsError

from app.errors import ProviderError, ProviderTimeout
from app.transport.antibot import is_challenge
from app.transport.cookies import CookieStore, DomainCookies
from app.transport.ratelimit import DomainRateLimiter
from app.transport.solver import ByparrSolver

Method = str


@dataclass(slots=True)
class HttpResponse:
    """Respuesta mínima, independiente del cliente HTTP usado."""

    status: int
    url: str
    content: bytes
    headers: Mapping[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        """Cuerpo decodificado como UTF-8 tolerante a errores."""
        return self.content.decode("utf-8", errors="replace")

    @property
    def ok(self) -> bool:
        """`True` para códigos 2xx."""
        return 200 <= self.status < 300

    def json(self) -> Any:
        """Cuerpo deserializado como JSON."""
        return json.loads(self.text)


@dataclass(slots=True)
class HttpStream:
    """Respuesta en streaming: cabeceras ya leídas, cuerpo por trozos."""

    status: int
    headers: Mapping[str, str]
    chunks: AsyncIterator[bytes]
    close: Callable[[], Awaitable[None]]


@dataclass(slots=True)
class _Prepared:
    headers: dict[str, str]
    cookies: dict[str, str]


class HttpSession:
    """Punto único de salida a Internet para los proveedores.

    Impersona un navegador con `curl_cffi`, respeta el rate-limit por dominio,
    reintenta fallos de red y, si hay `ByparrSolver`, resuelve el reto una sola
    vez por dominio reutilizando las cookies cacheadas.
    """

    def __init__(
        self,
        *,
        impersonate: str = "chrome",
        timeout: float = 15.0,
        retries: int = 2,
        default_headers: Mapping[str, str] | None = None,
        limiter: DomainRateLimiter | None = None,
        solver: ByparrSolver | None = None,
        cookie_store: CookieStore | None = None,
        session_factory: Callable[[], AsyncSession] | None = None,
        backoff: float = 0.2,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self._impersonate = impersonate
        self._timeout = timeout
        self._retries = max(0, retries)
        self._headers = dict(default_headers or {})
        self._limiter = limiter
        self._solver = solver
        self._cookies = cookie_store
        self._session_factory = session_factory or self._build_session
        self._backoff = backoff
        self._sleep = sleep
        self._session: AsyncSession | None = None
        self._locks: dict[str, asyncio.Lock] = {}

    def _build_session(self) -> AsyncSession:
        return AsyncSession(
            impersonate=self._impersonate,
            timeout=self._timeout,
            headers=self._headers,
        )

    def _ensure_session(self) -> AsyncSession:
        if self._session is None:
            self._session = self._session_factory()
        return self._session

    @property
    def antibot_enabled(self) -> bool:
        """`True` cuando hay solver y caché de cookies configurados."""
        return self._solver is not None and self._cookies is not None

    async def fetch_rendered(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> str | None:
        """Abre `url` en Byparr y devuelve el HTML ya renderizado (DOM)."""
        if self._solver is None:
            return None
        solution = await self._solver.solve(url, headers=headers)
        return solution.body or None

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        cookies: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """GET con reintentos y resolución de retos."""
        return await self.request(
            "GET", url, headers=headers, params=params, cookies=cookies
        )

    async def post(
        self,
        url: str,
        *,
        data: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        headers: Mapping[str, str] | None = None,
        cookies: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """POST con reintentos y resolución de retos."""
        return await self.request(
            "POST",
            url,
            data=data,
            json_body=json_body,
            headers=headers,
            cookies=cookies,
        )

    async def request(
        self,
        method: Method,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        cookies: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """Ejecuta la petición aplicando límites, reintentos y anti-bot."""
        domain = urlsplit(url).netloc or url
        if self._limiter is not None:
            await self._limiter.acquire(url)

        prepared = await self._prepare(domain, headers, cookies)
        response = await self._send(
            method,
            url,
            headers=prepared.headers,
            params=params,
            data=data,
            json_body=json_body,
            cookies=prepared.cookies,
        )

        if not self.antibot_enabled or not is_challenge(
            response.status, response.headers, response.content
        ):
            return response

        solved = await self._solve_once(
            domain, url, force=True, headers=prepared.headers
        )
        response = await self._send(
            method,
            url,
            headers={**prepared.headers, "User-Agent": solved.user_agent},
            params=params,
            data=data,
            json_body=json_body,
            cookies={**solved.cookies, **prepared.cookies},
        )
        if is_challenge(response.status, response.headers, response.content):
            raise ProviderError(f"Reto anti-bot no resuelto en {domain}")
        return response

    async def _prepare(
        self,
        domain: str,
        headers: Mapping[str, str] | None,
        cookies: Mapping[str, str] | None,
    ) -> _Prepared:
        merged_headers = {**self._headers, **(headers or {})}
        merged_cookies = dict(cookies or {})
        if self._cookies is not None:
            cached = await self._cookies.get(domain)
            if cached is not None:
                merged_headers["User-Agent"] = cached.user_agent
                merged_cookies = {**cached.cookies, **merged_cookies}
        return _Prepared(headers=merged_headers, cookies=merged_cookies)

    async def _solve_once(
        self,
        domain: str,
        url: str,
        *,
        force: bool,
        headers: Mapping[str, str] | None = None,
    ) -> DomainCookies:
        """Resuelve el reto del dominio una vez, con un lock por dominio."""
        if self._solver is None or self._cookies is None:
            raise ProviderError(f"Reto anti-bot sin solver configurado en {domain}")

        lock = self._locks.setdefault(domain, asyncio.Lock())
        async with lock:
            if not force:
                cached = await self._cookies.get(domain)
                if cached is not None:
                    return cached
            solver_headers: dict[str, str] | None = None
            if headers:
                referer = headers.get("Referer")
                if referer:
                    solver_headers = {"Referer": referer}
            solution = await self._solver.solve(url, headers=solver_headers)
            resolved = DomainCookies(
                cookies=solution.cookies, user_agent=solution.user_agent
            )
            await self._cookies.set(domain, resolved.cookies, resolved.user_agent)
            return resolved

    async def _send(
        self,
        method: Method,
        url: str,
        *,
        headers: Mapping[str, str],
        params: Mapping[str, str] | None,
        data: Mapping[str, str] | None,
        json_body: Any | None,
        cookies: Mapping[str, str] | None,
    ) -> HttpResponse:
        session = self._ensure_session()
        attempt = 0
        while True:
            try:
                response = await session.request(
                    method,
                    url,
                    headers=dict(headers) if headers else None,
                    params=dict(params) if params else None,
                    data=data,
                    json=json_body,
                    cookies=dict(cookies) if cookies else None,
                    impersonate=self._impersonate,
                    timeout=self._timeout,
                )
            except RequestsError as exc:
                if attempt >= self._retries:
                    raise ProviderError(f"Fallo de red en {url}: {exc}") from exc
                attempt += 1
                await self._sleep(self._backoff * attempt)
                continue
            except TimeoutError as exc:
                raise ProviderTimeout(f"Timeout en {url}") from exc

            return HttpResponse(
                status=response.status_code,
                url=str(response.url),
                content=response.content,
                headers=dict(response.headers),
            )

    async def open_stream(
        self, url: str, *, headers: Mapping[str, str] | None = None
    ) -> HttpStream:
        """GET en streaming con la misma sesión (cookies y rate-limit compartidos).

        Sin reintentos ni anti-bot: es para servir vídeo ya resuelto. El llamador
        debe invocar `close()` al terminar.
        """
        domain = urlsplit(url).netloc or url
        if self._limiter is not None:
            await self._limiter.acquire(url)
        prepared = await self._prepare(domain, headers, None)
        try:
            response = await self._ensure_session().request(
                "GET",
                url,
                headers=prepared.headers,
                cookies=prepared.cookies or None,
                impersonate=self._impersonate,
                timeout=self._timeout,
                stream=True,
            )
        except RequestsError as exc:
            raise ProviderError(f"Fallo de red en {url}: {exc}") from exc
        except TimeoutError as exc:
            raise ProviderTimeout(f"Timeout en {url}") from exc

        async def close() -> None:
            await response.aclose()

        return HttpStream(
            status=response.status_code,
            headers=dict(response.headers),
            chunks=response.aiter_content(),
            close=close,
        )

    async def close(self) -> None:
        """Cierra el cliente subyacente."""
        if self._session is not None:
            result = self._session.close()
            if asyncio.iscoroutine(result):
                await result
            self._session = None