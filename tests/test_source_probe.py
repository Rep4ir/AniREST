"""Comprobación de fuentes de vídeo antes de devolverlas (sin red)."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.extractors.probe import drop_dead_sources
from app.extractors.resolver import StreamResolver
from app.providers.base import BaseProvider
from app.schemas import (
    EpisodeDetails,
    EpisodeServer,
    SearchOptions,
    SearchResult,
    Settings,
    VideoSource,
)
from app.transport.http_session import HttpResponse

GOOD = "https://cdn.good/master.m3u8"
DEAD = "https://cdn.dead/master.m3u8"
HTML = "https://cdn.html/master.m3u8"
VIDEO = "https://cdn.good/video.mp4"

EPISODE = {
    "episode": {"id": "1-1", "number": 1, "url": "https://mock.local/ep/1"},
    "server": "SUB",
}


class FakeHttp:
    """Sesión HTTP falsa: responde según la URL y apunta cada llamada."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    async def get(self, url: str, **kwargs: Any) -> HttpResponse:
        return self._answer("GET", url, kwargs.get("headers"))

    async def request(self, method: str, url: str, **kwargs: Any) -> HttpResponse:
        return self._answer(method, url, kwargs.get("headers"))

    def _answer(
        self, method: str, url: str, headers: dict[str, str] | None
    ) -> HttpResponse:
        self.calls.append((method, url, dict(headers or {})))
        value = self.responses.get(url)
        if isinstance(value, Exception):
            raise value
        if isinstance(value, int):
            return HttpResponse(status=value, url=url, content=b"error code")
        return HttpResponse(status=200, url=url, content=value or b"")


def _source(url: str, kind: str = "m3u8", quality: str = "auto") -> VideoSource:
    return VideoSource(url=url, type=kind, quality=quality)


async def test_keeps_sources_that_answer() -> None:
    http = FakeHttp({GOOD: b"#EXTM3U\n#EXT-X-VERSION:3\n", VIDEO: b""})
    sources = [_source(GOOD), _source(VIDEO, "mp4")]

    kept = await drop_dead_sources(sources, http)

    assert kept == sources
    assert [call[0] for call in http.calls] == ["GET", "HEAD"]


async def test_drops_dead_error_status_and_bad_playlist() -> None:
    http = FakeHttp(
        {GOOD: b"\xef\xbb\xbf#EXTM3U\n", DEAD: 522, HTML: b"<!doctype html><html>"}
    )
    sources = [_source(GOOD), _source(DEAD), _source(HTML)]

    kept = await drop_dead_sources(sources, http)

    assert [source.url for source in kept] == [GOOD]


async def test_drops_source_that_raises() -> None:
    http = FakeHttp({GOOD: b"#EXTM3U\n", DEAD: RuntimeError("sin respuesta")})

    kept = await drop_dead_sources([_source(GOOD), _source(DEAD)], http)

    assert [source.url for source in kept] == [GOOD]


async def test_returns_everything_when_none_survives() -> None:
    http = FakeHttp({DEAD: 502})
    sources = [_source(DEAD), _source(HTML, "m3u8")]

    kept = await drop_dead_sources(sources, http)

    assert kept == sources


async def test_single_source_is_not_probed() -> None:
    http = FakeHttp({DEAD: 522})

    kept = await drop_dead_sources([_source(DEAD)], http)

    assert kept == [_source(DEAD)]
    assert http.calls == []


async def test_disabled_without_timeout_or_session() -> None:
    http = FakeHttp({DEAD: 522})
    sources = [_source(DEAD), _source(GOOD)]

    assert await drop_dead_sources(sources, http, budget=0) == sources
    assert await drop_dead_sources(sources, None) == sources
    assert http.calls == []


async def test_non_http_sources_are_kept() -> None:
    http = FakeHttp({GOOD: 500})
    sources = [_source("blob:https://cdn/abc"), _source(GOOD)]

    kept = await drop_dead_sources(sources, http)

    assert [source.url for source in kept] == ["blob:https://cdn/abc"]


async def test_probe_sends_range_and_referer() -> None:
    http = FakeHttp({GOOD: b"#EXTM3U\n"})

    await drop_dead_sources(
        [_source(GOOD), _source(DEAD, "m3u8")],
        http,
        headers={"Referer": "https://www.animelatinohd.com/"},
    )

    headers = http.calls[0][2]
    assert headers["Referer"] == "https://www.animelatinohd.com/"
    assert headers["Range"].startswith("bytes=")


class SourcesProvider(BaseProvider):
    """Proveedor que ya devuelve fuentes resueltas."""

    name = ""

    async def search(self, options: SearchOptions) -> list[SearchResult]:
        return []

    async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
        return []

    async def find_episode_server(
        self, episode: EpisodeDetails, server: str
    ) -> EpisodeServer:
        return EpisodeServer(
            server="SUB",
            headers={"Referer": "https://www.animelatinohd.com/"},
            video_sources=[
                _source(GOOD, quality="1080p"),
                _source(DEAD),
            ],
        )

    def get_settings(self) -> Settings:
        return Settings(episode_servers=["SUB"], supports_dub=True)


def test_episode_server_filters_dead_sources_and_caches_result(
    client: TestClient,
) -> None:
    fake = FakeHttp({GOOD: b"#EXTM3U\n", DEAD: 522})
    client.app.state.providers["mock"] = SourcesProvider(http=None)  # type: ignore[arg-type]
    client.app.state.resolver = StreamResolver([])
    client.app.state.http = fake

    first = client.post("/mock/episode-server", json=EPISODE)
    probed = len(fake.calls)
    second = client.post("/mock/episode-server", json=EPISODE)

    assert first.status_code == 200
    assert [item["url"] for item in second.json()["videoSources"]] == [GOOD]
    assert first.json() == second.json()
    assert probed == 2
    assert len(fake.calls) == probed
