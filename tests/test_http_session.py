"""HttpSession: mapeo de respuesta, reintentos y rate-limit (sin red)."""

from __future__ import annotations

from typing import Any

import pytest
from curl_cffi.requests.errors import RequestsError

from app.errors import ProviderError
from app.transport.http_session import HttpSession


class FakeResponse:
    def __init__(
        self, status_code: int = 200, body: bytes = b"ok", url: str = ""
    ) -> None:
        self.status_code = status_code
        self.content = body
        self.url = url
        self.headers = {"content-type": "text/html"}


class FakeAsyncSession:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    async def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def sleeps() -> list[float]:
    return []


def make_session(
    responses: list[Any], sleeps: list[float], limiter: Any = None
) -> tuple[HttpSession, FakeAsyncSession]:
    fake = FakeAsyncSession(responses)
    session = HttpSession(
        session_factory=lambda: fake,
        limiter=limiter,
        retries=2,
        backoff=0.5,
        sleep=lambda seconds: _record(sleeps, seconds),
    )
    return session, fake


async def _record(sleeps: list[float], seconds: float) -> None:
    sleeps.append(seconds)


@pytest.mark.asyncio
async def test_get_maps_response(sleeps: list[float]) -> None:
    session, fake = make_session([FakeResponse(200, b'{"a": 1}', "https://x/")], sleeps)
    response = await session.get("https://x/", headers={"Accept": "*/*"})
    assert response.ok
    assert response.json() == {"a": 1}
    assert fake.calls[0]["method"] == "GET"
    assert fake.calls[0]["headers"] == {"Accept": "*/*"}
    await session.close()
    assert fake.closed


@pytest.mark.asyncio
async def test_retries_on_network_error(sleeps: list[float]) -> None:
    session, fake = make_session(
        [RequestsError("boom"), FakeResponse(200, b"ok", "https://x/")], sleeps
    )
    response = await session.get("https://x/")
    assert response.status == 200
    assert len(fake.calls) == 2
    assert sleeps == [0.5]


@pytest.mark.asyncio
async def test_gives_up_after_retries(sleeps: list[float]) -> None:
    session, fake = make_session([RequestsError("boom")] * 3, sleeps)
    with pytest.raises(ProviderError):
        await session.get("https://x/")
    assert len(fake.calls) == 3
    assert sleeps == [0.5, 1.0]


@pytest.mark.asyncio
async def test_rate_limiter_called(sleeps: list[float]) -> None:
    acquired: list[str] = []

    class Limiter:
        async def acquire(self, url: str) -> None:
            acquired.append(url)

    session, _ = make_session(
        [FakeResponse(200, b"ok", "https://x/")], sleeps, Limiter()
    )
    await session.post("https://x/api", json_body={"q": "a"})
    assert acquired == ["https://x/api"]


@pytest.mark.asyncio
async def test_post_sends_json(sleeps: list[float]) -> None:
    session, fake = make_session([FakeResponse(201, b"{}", "https://x/")], sleeps)
    await session.post("https://x/api", json_body={"q": "a"})
    assert fake.calls[0]["json"] == {"q": "a"}
