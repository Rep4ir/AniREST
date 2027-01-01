"""Cliente del servicio Byparr (API compatible con FlareSolverr)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from curl_cffi.requests import AsyncSession

from app.errors import AniRestError


class SolverError(AniRestError):
    """El servicio anti-bot no pudo resolver el reto."""

    status_code = 502
    code = "solver_error"


@dataclass(frozen=True, slots=True)
class Solution:
    """Resultado de resolver un reto en el navegador de Byparr."""

    url: str
    status: int
    body: str
    cookies: dict[str, str] = field(default_factory=dict)
    user_agent: str = ""


class ByparrSolver:
    """Pide a Byparr que abra una URL y devuelve cookies + user-agent.

    Byparr corre como servicio aparte (`ghcr.io/thephaseless/byparr`, puerto
    8191) y expone `POST /v1` con el formato de FlareSolverr.
    """

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 60.0,
        max_timeout_ms: int = 60_000,
        session_factory: Callable[[], AsyncSession] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self._endpoint = base_url.rstrip("/") + "/v1"
        self._timeout = timeout
        self._max_timeout_ms = max_timeout_ms
        self._sleep = sleep
        self._session_factory = session_factory or self._build_session
        self._session: AsyncSession | None = None

    def _build_session(self) -> AsyncSession:
        return AsyncSession(timeout=self._timeout)

    def _ensure_session(self) -> AsyncSession:
        if self._session is None:
            self._session = self._session_factory()
        return self._session

    async def solve(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> Solution:
        """Resuelve el reto de `url` y devuelve la solución de Byparr."""
        payload: dict[str, Any] = {
            "cmd": "request.get",
            "url": url,
            "maxTimeout": self._max_timeout_ms,
            "returnOnlyCookies": False,
        }
        if headers:
            payload["headers"] = dict(headers)

        try:
            response = await self._ensure_session().post(
                self._endpoint, json=payload, timeout=self._timeout
            )
        except Exception as exc:  # noqa: BLE001 - el cliente lanza errores variados
            raise SolverError(f"Byparr inaccesible: {exc}") from exc

        if response.status_code != 200:
            raise SolverError(f"Byparr devolvió HTTP {response.status_code}")

        try:
            data: dict[str, Any] = response.json()
        except ValueError as exc:
            raise SolverError("Respuesta de Byparr no es JSON") from exc

        if data.get("status") != "ok":
            message = data.get("message") or "sin detalle"
            raise SolverError(f"Byparr no resolvió el reto: {message}")

        solution = data.get("solution") or {}
        cookies = {
            str(item["name"]): str(item["value"])
            for item in solution.get("cookies") or []
            if isinstance(item, dict) and "name" in item and "value" in item
        }
        body = solution.get("response") or ""
        return Solution(
            url=str(solution.get("url", url)),
            status=int(solution.get("status", 0) or 0),
            body=str(body),
            cookies=cookies,
            user_agent=str(solution.get("userAgent", "")),
        )

    async def close(self) -> None:
        """Cierra el cliente HTTP del servicio."""
        if self._session is not None:
            result = self._session.close()
            if asyncio.iscoroutine(result):
                await result
            self._session = None