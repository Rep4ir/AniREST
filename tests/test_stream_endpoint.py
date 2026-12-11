"""Endpoints de la fase 7: `GET /stream` y resolución dentro de episode-server."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.extractors.base import BaseExtractor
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

EPISODE = {
    "episode": {
        "id": "1-1",
        "number": 1,
        "url": "https://mock.local/anime/1/episode/1",
    },
    "server": "LAT",
}


class FakeExtractor(BaseExtractor):
    """Devuelve siempre la misma fuente y cuenta las llamadas."""

    name = ""
    hosts = ("voe.sx", "*")

    def __init__(self, sources: list[VideoSource] | None = None) -> None:
        super().__init__()
        self.sources = (
            sources
            if sources is not None
            else [
                VideoSource(url="https://cdn/real.m3u8", type="m3u8", quality="1080p")
            ]
        )
        self.calls: list[str] = []

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        self.calls.append(url)
        return self.sources


class UnknownProvider(BaseProvider):
    """Proveedor que solo devuelve el embed, sin resolver."""

    name = ""

    async def search(self, options: SearchOptions) -> list[SearchResult]:
        return []

    async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
        return []

    async def find_episode_server(
        self, episode: EpisodeDetails, server: str
    ) -> EpisodeServer:
        return EpisodeServer(
            server="LAT",
            headers={"Referer": "https://mock.local/"},
            video_sources=[
                VideoSource(url="https://voe.sx/e/abc", type="unknown", quality="LAT")
            ],
        )

    def get_settings(self) -> Settings:
        return Settings(episode_servers=["LAT"], supports_dub=False)


def test_stream_endpoint_returns_sources(client: TestClient) -> None:
    client.app.state.resolver = StreamResolver([FakeExtractor()])

    response = client.get("/stream", params={"url": "https://voe.sx/e/abc"})

    assert response.status_code == 200
    body = response.json()
    assert body["url"] == "https://voe.sx/e/abc"
    assert body["videoSources"][0]["url"] == "https://cdn/real.m3u8"
    assert body["videoSources"][0]["type"] == "m3u8"


def test_stream_endpoint_caches(client: TestClient) -> None:
    extractor = FakeExtractor()
    client.app.state.resolver = StreamResolver([extractor])

    first = client.get("/stream", params={"url": "https://voe.sx/e/abc"})
    second = client.get("/stream", params={"url": "https://voe.sx/e/abc"})

    assert first.json() == second.json()
    assert extractor.calls == ["https://voe.sx/e/abc"]


def test_stream_endpoint_without_extractor(client: TestClient) -> None:
    client.app.state.resolver = StreamResolver([])

    response = client.get("/stream", params={"url": "https://voe.sx/e/abc"})

    assert response.status_code == 502
    assert response.json()["code"] == "extractor_error"


def test_stream_endpoint_disabled(client: TestClient) -> None:
    client.app.state.resolver = None

    response = client.get("/stream", params={"url": "https://voe.sx/e/abc"})

    assert response.status_code == 502
    assert "desactivados" in response.json()["message"]


def test_episode_server_resolves_unknown_sources(client: TestClient) -> None:
    client.app.state.providers["mock"] = UnknownProvider(http=None)  # type: ignore[arg-type]
    client.app.state.resolver = StreamResolver([FakeExtractor()])

    response = client.post("/mock/episode-server", json=EPISODE)

    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert body["videoSources"][0]["url"] == "https://cdn/real.m3u8"
    assert body["headers"] == {"Referer": "https://mock.local/"}


def test_episode_server_keeps_embed_when_resolution_fails(
    client: TestClient,
) -> None:
    client.app.state.providers["mock"] = UnknownProvider(http=None)  # type: ignore[arg-type]
    client.app.state.resolver = StreamResolver([FakeExtractor(sources=[])])

    response = client.post("/mock/episode-server", json=EPISODE)

    assert response.status_code == 200
    assert response.json()["videoSources"][0]["url"] == "https://voe.sx/e/abc"


def test_episode_server_without_resolver_is_unchanged(client: TestClient) -> None:
    client.app.state.providers["mock"] = UnknownProvider(http=None)  # type: ignore[arg-type]
    client.app.state.resolver = None

    response = client.post("/mock/episode-server", json=EPISODE)

    assert response.status_code == 200
    assert response.json()["videoSources"][0]["type"] == "unknown"


def test_extractors_endpoint_lists_loaded_extractors(client: TestClient) -> None:
    client.app.state.resolver = StreamResolver([FakeExtractor()])

    response = client.get("/extractors")

    assert response.status_code == 200
    body: list[dict[str, Any]] = response.json()
    assert [item["hosts"] for item in body] == [["voe.sx", "*"]]
    assert body[0]["timeout"] > 0


def test_extractors_endpoint_without_resolver(client: TestClient) -> None:
    client.app.state.resolver = None

    assert client.get("/extractors").json() == []
