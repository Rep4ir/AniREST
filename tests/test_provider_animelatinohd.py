"""Proveedor animelatinohd: parseo del flight stream de Next.js sin red.

Las fixtures son capturas reales del 2026-12-10.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from app.errors import ProviderError
from app.providers.animelatinohd import (
    BASE_URL,
    AnimeLatinoHDProvider,
    _flight,
    _payload,
)
from app.schemas import EpisodeDetails, Media, SearchOptions
from app.transport.http_session import HttpResponse

FIXTURES = Path(__file__).parent / "fixtures" / "animelatinohd"


class FakeHttp:
    """Sustituto de `HttpSession` que sirve respuestas por subcadena de URL."""

    def __init__(self, responses: Mapping[str, HttpResponse]) -> None:
        self.responses = dict(responses)
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        cookies: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        self.calls.append((url, dict(params) if params else None))
        for fragment, response in self.responses.items():
            if fragment in url:
                return response
        raise AssertionError(f"URL no esperada: {url}")


def html_response(name: str, url: str = BASE_URL) -> HttpResponse:
    """Respuesta 200 con el HTML de una fixture."""
    body = (FIXTURES / name).read_bytes()
    return HttpResponse(status=200, url=url, content=body)


def provider_with(
    responses: Mapping[str, HttpResponse],
) -> tuple[AnimeLatinoHDProvider, FakeHttp]:
    http = FakeHttp(responses)
    return AnimeLatinoHDProvider(http), http  # type: ignore[arg-type]


def options(query: str = "naruto", **media: object) -> SearchOptions:
    payload: dict[str, object] = {"id": 1, "synonyms": [], "isAdult": False}
    payload.update(media)
    return SearchOptions(
        media=Media(**payload),  # type: ignore[arg-type]
        query=query,
        dub=False,
    )


def test_settings_exposes_both_languages() -> None:
    provider, _ = provider_with({})
    settings = provider.get_settings()
    assert settings.episode_servers == ["SUB", "LAT", "CAST"]
    assert settings.supports_dub is True


async def test_search_parses_directory_results() -> None:
    provider, http = provider_with({"/directorio": html_response("search.html")})

    results = await provider.search(options("naruto"))

    assert len(results) == 11
    assert results[0].id == "the-last-naruto-the-movie"
    assert results[0].title == "The Last: Naruto the Movie"
    assert results[0].url == f"{BASE_URL}/anime/the-last-naruto-the-movie"
    assert results[0].sub_or_dub == "both"
    assert http.calls == [(f"{BASE_URL}/directorio", {"search": "naruto"})]


async def test_search_falls_back_to_media_title() -> None:
    provider, http = provider_with({"/directorio": html_response("search.html")})

    await provider.search(options(query="", romajiTitle="Naruto"))

    assert http.calls[0][1] == {"search": "Naruto"}


async def test_search_without_query_returns_empty() -> None:
    provider, http = provider_with({})

    assert await provider.search(options(query="")) == []
    assert http.calls == []


async def test_find_episodes_sorts_ascending() -> None:
    provider, _ = provider_with(
        {"/anime/naruto-shippuden": html_response("anime.html")}
    )

    episodes = await provider.find_episodes("naruto-shippuden")

    assert len(episodes) == 500
    assert episodes[0].number == 1
    assert episodes[-1].number == 500
    assert episodes[0].id == "naruto-shippuden:1"
    assert episodes[0].url == f"{BASE_URL}/ver/naruto-shippuden/1"
    assert episodes[0].title == "Episodio 1"


async def test_find_episodes_reports_site_failure() -> None:
    failure = HttpResponse(status=403, url=f"{BASE_URL}/anime/naruto", content=b"")
    provider, _ = provider_with({"/anime/naruto": failure})

    with pytest.raises(ProviderError, match="403"):
        await provider.find_episodes("naruto")


async def test_episode_server_returns_every_player_by_default() -> None:
    provider, _ = provider_with({"/ver/": html_response("episode.html")})
    episode = EpisodeDetails(
        id="the-last-naruto-the-movie:1",
        number=1,
        url=f"{BASE_URL}/ver/the-last-naruto-the-movie/1",
    )

    server = await provider.find_episode_server(episode, "default")

    assert server.server == "default"
    assert [s.quality for s in server.video_sources] == [
        "SUB Epsilon",
        "SUB Delta",
        "SUB Gamma",
        "LAT Epsilon",
        "LAT Delta",
        "LAT Gamma",
    ]
    assert server.video_sources[0].url.startswith(
        "https://website.animelatinohd.com/v/"
    )
    assert server.headers == {"Referer": f"{BASE_URL}/"}


async def test_episode_server_filters_by_language() -> None:
    provider, _ = provider_with({"/ver/": html_response("episode.html")})
    episode = EpisodeDetails(
        id="the-last-naruto-the-movie:1",
        number=1,
        url=f"{BASE_URL}/ver/the-last-naruto-the-movie/1",
    )

    server = await provider.find_episode_server(episode, "lat")

    assert server.server == "LAT"
    assert [s.label for s in server.video_sources] == ["Epsilon", "Delta", "Gamma"]


async def test_episode_server_rejects_unknown_server() -> None:
    provider, _ = provider_with({})
    episode = EpisodeDetails(id="x:1", number=1, url=f"{BASE_URL}/ver/x/1")

    with pytest.raises(ProviderError, match="Servidor desconocido"):
        await provider.find_episode_server(episode, "magia")


def test_flight_rejects_page_without_stream() -> None:
    with pytest.raises(ProviderError, match="stream de Next.js"):
        _flight("<html><body>Just a moment...</body></html>")


def test_payload_without_data_key() -> None:
    html = '<script>self.__next_f.push([1,"1:{\\"props\\":{}}"])</script>'

    with pytest.raises(ProviderError, match="'data'"):
        _payload(html)


def test_payload_unwraps_flight_escapes() -> None:
    html = (FIXTURES / "search.html").read_text(encoding="utf-8")

    payload = _payload(html)

    assert isinstance(payload, list)
    assert payload[0]["slug"] == "the-last-naruto-the-movie"


async def test_cast_is_an_accepted_server() -> None:
    provider, _ = provider_with({"/ver/": html_response("episode.html")})
    episode = EpisodeDetails(id="x:1", number=1, url=f"{BASE_URL}/ver/x/1")

    for alias in ("CAST", "castellano", "es-es"):
        with pytest.raises(ProviderError, match="no tiene fuentes"):
            await provider.find_episode_server(episode, alias)


def test_site_language_esp_maps_to_cast() -> None:
    from app.providers.animelatinohd import _language, _normalize_server

    assert _language({"language": "ESP"}) == "CAST"
    assert _normalize_server("esp") == "CAST"
