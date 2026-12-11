"""Flujo completo: reto → solver → cookies cacheadas → reintento."""

from __future__ import annotations

from typing import Any

import pytest

from app.cache.memory import MemoryCache
from app.errors import ProviderError
from app.transport.cookies import CookieStore
from app.transport.http_session import HttpSession
from app.transport.solver import Solution, SolverError
from tests.helpers import FakeClock

CHALLENGE = b"<html><title>Just a moment...</title></html>"
PAGE = b"<html>catalogo</html>"


class FakeResponse:
    def __init__(self, status_code: int, body: bytes, url: str = "") -> None:
        self.status_code = status_code
        self.content = body
        self.url = url
        self.headers = {"server": "cloudflare"}


class FakeAsyncSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)

    def close(self) -> None:
        pass


class FakeSolver:
    def __init__(self, solution: Solution | Exception) -> None:
        self.solution = solution
        self.calls: list[str] = []

    async def solve(self, url: str) -> Solution:
        self.calls.append(url)
        if isinstance(self.solution, Exception):
            raise self.solution
        return self.solution

    async def close(self) -> None:
        pass


def build(
    fake: FakeAsyncSession, solver: FakeSolver, store: CookieStore | None = None
) -> HttpSession:
    return HttpSession(
        session_factory=lambda: fake,
        solver=solver,  # type: ignore[arg-type]
        cookie_store=store or CookieStore(MemoryCache(clock=FakeClock())),
        retries=0,
        sleep=_noop,
    )


async def _noop(_: float) -> None:
    return None


SOLUTION = Solution(
    url="https://site.test/",
    status=200,
    body="<html>ok</html>",
    cookies={"cf_clearance": "abc"},
    user_agent="UA-Byparr",
)


@pytest.mark.asyncio
async def test_challenge_is_solved_and_retried() -> None:
    fake = FakeAsyncSession([FakeResponse(403, CHALLENGE), FakeResponse(200, PAGE)])
    solver = FakeSolver(SOLUTION)
    session = build(fake, solver)

    response = await session.get("https://site.test/catalogo")

    assert response.status == 200
    assert solver.calls == ["https://site.test/catalogo"]
    retry = fake.calls[1]
    assert retry["cookies"] == {"cf_clearance": "abc"}
    assert retry["headers"]["User-Agent"] == "UA-Byparr"


@pytest.mark.asyncio
async def test_cookies_reused_on_next_request() -> None:
    store = CookieStore(MemoryCache(clock=FakeClock()))
    first = FakeAsyncSession([FakeResponse(403, CHALLENGE), FakeResponse(200, PAGE)])
    solver = FakeSolver(SOLUTION)
    await build(first, solver, store).get("https://site.test/a")
    assert len(solver.calls) == 1

    second = FakeAsyncSession([FakeResponse(200, PAGE)])
    response = await build(second, solver, store).get("https://site.test/b")

    assert response.status == 200
    assert len(solver.calls) == 1
    assert second.calls[0]["cookies"] == {"cf_clearance": "abc"}
    assert second.calls[0]["headers"]["User-Agent"] == "UA-Byparr"


@pytest.mark.asyncio
async def test_solver_failure_propagates() -> None:
    fake = FakeAsyncSession([FakeResponse(403, CHALLENGE)])
    solver = FakeSolver(SolverError("Byparr no resolvió el reto: timeout"))
    with pytest.raises(SolverError):
        await build(fake, solver).get("https://site.test/")


@pytest.mark.asyncio
async def test_challenge_surviving_solve_raises() -> None:
    fake = FakeAsyncSession(
        [FakeResponse(403, CHALLENGE), FakeResponse(403, CHALLENGE)]
    )
    with pytest.raises(ProviderError):
        await build(fake, FakeSolver(SOLUTION)).get("https://site.test/")


@pytest.mark.asyncio
async def test_without_solver_challenge_is_returned() -> None:
    fake = FakeAsyncSession([FakeResponse(403, CHALLENGE)])
    session = HttpSession(session_factory=lambda: fake, retries=0)
    response = await session.get("https://site.test/")
    assert response.status == 403
    assert len(fake.calls) == 1


@pytest.mark.asyncio
async def test_plain_403_is_not_solved() -> None:
    fake = FakeAsyncSession([FakeResponse(403, b"<h1>Forbidden</h1>")])
    solver = FakeSolver(SOLUTION)
    response = await build(fake, solver).get("https://site.test/")
    assert response.status == 403
    assert solver.calls == []
