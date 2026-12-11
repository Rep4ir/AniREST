"""Los endpoints cachean con el TTL configurado."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.cache.memory import MemoryCache
from tests.helpers import FakeClock

SEARCH_BODY = {
    "media": {"id": 1, "synonyms": [], "isAdult": False},
    "query": "mock",
    "dub": False,
}


@pytest.fixture
def clocked(client: TestClient) -> tuple[TestClient, FakeClock]:
    clock = FakeClock()
    client.app.state.cache = MemoryCache(clock=clock)  # type: ignore[attr-defined]
    return client, clock


def test_search_is_cached(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = client.app.state.providers["mock"]  # type: ignore[attr-defined]
    calls = 0
    original = provider.search

    async def counted(options):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return await original(options)

    monkeypatch.setattr(provider, "search", counted)

    assert client.post("/mock/search", json=SEARCH_BODY).status_code == 200
    assert client.post("/mock/search", json=SEARCH_BODY).status_code == 200
    assert calls == 1


def test_search_cache_expires(
    clocked: tuple[TestClient, FakeClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, clock = clocked
    provider = client.app.state.providers["mock"]  # type: ignore[attr-defined]
    calls = 0
    original = provider.search

    async def counted(options):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return await original(options)

    monkeypatch.setattr(provider, "search", counted)

    client.post("/mock/search", json=SEARCH_BODY)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    clock.advance(settings.search_ttl - 1)
    client.post("/mock/search", json=SEARCH_BODY)
    assert calls == 1

    clock.advance(2)
    client.post("/mock/search", json=SEARCH_BODY)
    assert calls == 2


def test_stream_uses_short_ttl(
    clocked: tuple[TestClient, FakeClock], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, clock = clocked
    provider = client.app.state.providers["mock"]  # type: ignore[attr-defined]
    calls = 0
    original = provider.find_episode_server

    async def counted(episode, server):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return await original(episode, server)

    monkeypatch.setattr(provider, "find_episode_server", counted)
    body = {
        "episode": {"id": "1-1", "number": 1, "url": "https://mock.local/1"},
        "server": "default",
    }

    client.post("/mock/episode-server", json=body)
    settings = client.app.state.settings  # type: ignore[attr-defined]
    clock.advance(settings.stream_ttl + 1)
    client.post("/mock/episode-server", json=body)
    assert calls == 2
