"""Cliente Byparr: payload, parseo de la solución y errores."""

from __future__ import annotations

from typing import Any

import pytest

from app.transport.solver import ByparrSolver, SolverError


class FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def post(self, url: str, **kwargs: Any) -> Any:
        self.calls.append({"url": url, **kwargs})
        return self.response

    def close(self) -> None:
        self.closed = True


def build(response: Any) -> tuple[ByparrSolver, FakeSession]:
    fake = FakeSession(response)
    solver = ByparrSolver("http://byparr:8191/", session_factory=lambda: fake)
    return solver, fake


OK_PAYLOAD = {
    "status": "ok",
    "message": "Challenge solved!",
    "solution": {
        "url": "https://site.test/catalogo",
        "status": 200,
        "response": "<html>ok</html>",
        "userAgent": "Mozilla/5.0 Byparr",
        "cookies": [
            {"name": "cf_clearance", "value": "abc", "domain": ".site.test"},
            {"name": "otra", "value": "1"},
        ],
    },
}


@pytest.mark.asyncio
async def test_posts_flaresolverr_payload() -> None:
    solver, fake = build(FakeResponse(200, OK_PAYLOAD))
    await solver.solve("https://site.test/catalogo")

    assert fake.calls[0]["url"] == "http://byparr:8191/v1"
    assert fake.calls[0]["json"] == {
        "cmd": "request.get",
        "url": "https://site.test/catalogo",
        "maxTimeout": 60_000,
    }


@pytest.mark.asyncio
async def test_parses_solution() -> None:
    solver, _ = build(FakeResponse(200, OK_PAYLOAD))
    solution = await solver.solve("https://site.test/catalogo")

    assert solution.status == 200
    assert solution.body == "<html>ok</html>"
    assert solution.user_agent == "Mozilla/5.0 Byparr"
    assert solution.cookies == {"cf_clearance": "abc", "otra": "1"}


@pytest.mark.asyncio
async def test_error_status_raises() -> None:
    solver, _ = build(
        FakeResponse(200, {"status": "error", "message": "Timeout after 60s"})
    )
    with pytest.raises(SolverError) as excinfo:
        await solver.solve("https://site.test/")
    assert "Timeout after 60s" in str(excinfo.value)
    assert excinfo.value.status_code == 502


@pytest.mark.asyncio
async def test_http_error_raises() -> None:
    solver, _ = build(FakeResponse(500, {}))
    with pytest.raises(SolverError):
        await solver.solve("https://site.test/")


@pytest.mark.asyncio
async def test_invalid_json_raises() -> None:
    solver, _ = build(FakeResponse(200, ValueError("no json")))
    with pytest.raises(SolverError):
        await solver.solve("https://site.test/")


@pytest.mark.asyncio
async def test_close_closes_session() -> None:
    solver, fake = build(FakeResponse(200, OK_PAYLOAD))
    await solver.solve("https://site.test/")
    await solver.close()
    assert fake.closed
