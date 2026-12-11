"""Extractor de animelatinohd: bridge, desempaquetado y fuente final."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from app.errors import ExtractorError
from app.extractors.animelatinohd import (
    AnimelatinoBridgeExtractor,
    LuluStreamExtractor,
    media_url,
    unpack,
)
from app.transport.http_session import HttpResponse

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BRIDGE_HTML = (FIXTURES / "animelatinohd" / "bridge.html").read_text(encoding="utf-8")
PLAYER_HTML = (FIXTURES / "lulustream" / "player.html").read_text(encoding="utf-8")

BRIDGE_URL = "https://website.animelatinohd.com/v/the-last-naruto-the-movie-episodio-1/token"
IFRAME_URL = "https://lplaygo.com/e/eadd2mufsn33"


class FakeHttp:
    """Devuelve respuestas por URL y apunta las peticiones hechas."""

    def __init__(self, routes: Mapping[str, HttpResponse]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    async def get(
        self, url: str, *, headers: Mapping[str, str] | None = None
    ) -> HttpResponse:
        self.calls.append((url, dict(headers) if headers else None))
        return self.routes[url]


def _page(url: str, text: str, status: int = 200) -> HttpResponse:
    return HttpResponse(status=status, url=url, content=text.encode("utf-8"))


def test_unpack_resolves_packed_script() -> None:
    packed = (
        "eval(function(p,a,c,k,e,d){while(c--)if(k[c])p=p.replace(new RegExp("
        "'\\\\b'+c.toString(a)+'\\\\b','g'),k[c]);return p}('0(\"1\").2({3:4})',5,5,"
        "'jwplayer|vplayer|setup|file|master'.split('|'))"
    )

    assert "file:master" in unpack(packed)
    assert "jwplayer(\"vplayer\")" in unpack(packed)


def test_unpack_keeps_plain_script() -> None:
    assert unpack("var a = 1;") == "var a = 1;"


def test_media_url_from_real_player_page() -> None:
    url = media_url(PLAYER_HTML)

    assert url is not None
    assert url.startswith("https://")
    assert ".m3u8" in url


def test_media_url_without_video_returns_none() -> None:
    assert media_url(BRIDGE_HTML) is None


async def test_bridge_extractor_follows_iframe() -> None:
    http = FakeHttp(
        {
            BRIDGE_URL: _page(BRIDGE_URL, BRIDGE_HTML),
            IFRAME_URL: _page(IFRAME_URL, PLAYER_HTML),
        }
    )

    sources = await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]

    assert len(sources) == 1
    assert sources[0].type == "m3u8"
    assert ".m3u8" in sources[0].url
    assert http.calls[0] == (BRIDGE_URL, {"Referer": "https://www.animelatinohd.com/"})
    assert http.calls[1] == (IFRAME_URL, {"Referer": BRIDGE_URL})


async def test_bridge_extractor_reports_expired_link() -> None:
    http = FakeHttp({BRIDGE_URL: _page(BRIDGE_URL, "El enlace ha expirado.", 403)})

    with pytest.raises(ExtractorError, match="caducado"):
        await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]


async def test_bridge_extractor_without_iframe() -> None:
    http = FakeHttp({BRIDGE_URL: _page(BRIDGE_URL, "<html><body>nada</body></html>")})

    with pytest.raises(ExtractorError, match="iframe"):
        await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]


async def test_lulustream_extractor_uses_referer() -> None:
    http = FakeHttp({IFRAME_URL: _page(IFRAME_URL, PLAYER_HTML)})

    sources = await LuluStreamExtractor(http=http).extract(IFRAME_URL, BRIDGE_URL)  # type: ignore[arg-type]

    assert http.calls == [(IFRAME_URL, {"Referer": BRIDGE_URL})]
    assert sources[0].type == "m3u8"


async def test_lulustream_extractor_rejects_error_page() -> None:
    http = FakeHttp({IFRAME_URL: _page(IFRAME_URL, "", 500)})

    with pytest.raises(ExtractorError, match="respondió 500"):
        await LuluStreamExtractor(http=http).extract(IFRAME_URL)  # type: ignore[arg-type]


async def test_extractors_require_http_session() -> None:
    with pytest.raises(ExtractorError, match="HttpSession"):
        await LuluStreamExtractor().extract(IFRAME_URL)
