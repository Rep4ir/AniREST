"""VOE: descifrado de la carga, redirecciones y orden delegar-antes-de-parsear."""

from __future__ import annotations

import base64
import codecs
import json
from collections.abc import Mapping

import pytest

from app.errors import ExtractorError
from app.extractors.animelatinohd import (
    AnimelatinoBridgeExtractor,
    is_demo,
    media_url,
)
from app.extractors.base import EXTRACTORS
from app.extractors.voe import (
    VOE_MARKERS,
    VoeExtractor,
    decode_payload,
    find_sources,
    looks_like_voe,
)
from app.transport.http_session import HttpResponse

BUNNY = "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_5MB.mp4"
HLS = "https://cdn.example.net/hls/abc/master.m3u8?t=1"
MP4 = "https://cdn.example.net/mp4/abc.mp4?t=1"
BRIDGE_URL = "https://website.animelatinohd.com/v/x/token"
EMBED = "https://allisonargueworker.com/e/abc123"


def encode_payload(data: dict[str, str]) -> str:
    """Inverso de `decode_payload`, con separadores de relleno."""
    step = base64.b64encode(json.dumps(data).encode()).decode()[::-1]
    shifted = "".join(chr(ord(char) + 3) for char in step)
    text = base64.b64encode(shifted.encode("latin-1")).decode()
    for index, marker in enumerate(VOE_MARKERS):
        cut = 3 + index * 4
        text = text[:cut] + marker + text[cut:]
    return codecs.encode(text, "rot13")


def voe_page(data: dict[str, str]) -> str:
    blob = json.dumps([encode_payload(data)])
    return (
        f'<html><script>var p="{BUNNY}";</script>'
        f'<script type="application/json">{blob}</script></html>'
    )


class FakeHttp:
    def __init__(self, routes: Mapping[str, str]) -> None:
        self.routes = routes
        self.calls: list[str] = []

    async def get(
        self, url: str, *, headers: Mapping[str, str] | None = None
    ) -> HttpResponse:
        self.calls.append(url)
        return HttpResponse(
            status=200, url=url, content=self.routes[url].encode("utf-8")
        )


def test_is_demo_is_case_insensitive() -> None:
    assert is_demo(BUNNY)
    assert is_demo("https://X.com/Demo/a.mp4")
    assert not is_demo(HLS)


def test_media_url_rejects_demo() -> None:
    html = f'<script>file:"{BUNNY}"</script>'
    assert media_url(html) is None
    assert media_url(f"<video src='{BUNNY}'></video>") is None


def test_media_url_skips_demo_and_takes_real() -> None:
    html = f'<script>file:"{BUNNY}"; file:"{HLS}"</script>'
    assert media_url(html) == HLS


def test_media_url_accepts_real() -> None:
    html = '<script>file:"https://real-cdn.com/video.m3u8?token=abc"</script>'
    assert media_url(html) == "https://real-cdn.com/video.m3u8?token=abc"


def test_decode_payload_roundtrip() -> None:
    data = {"source": HLS, "direct_access_url": MP4}
    assert decode_payload(encode_payload(data)) == data


def test_decode_payload_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        decode_payload("no es una carga")


def test_find_sources_orders_hls_then_mp4_and_ignores_placeholder() -> None:
    sources = find_sources(voe_page({"source": HLS, "direct_access_url": MP4}))
    assert [s.url for s in sources] == [HLS, MP4]
    assert [s.type for s in sources] == ["m3u8", "mp4"]


def test_find_sources_drops_demo_urls() -> None:
    assert find_sources(voe_page({"source": BUNNY})) == []


def test_voe_matches_mirrors_only() -> None:
    extractor = VoeExtractor()
    assert extractor.matches(EMBED)
    assert extractor.matches("https://voe.sx/e/abc")
    assert not extractor.matches("https://evil.example/voe.sx/e/abc")
    assert VoeExtractor in EXTRACTORS


def test_looks_like_voe_by_content() -> None:
    stub = "<script>window.location.href = 'https://other.example/e/abc';</script>"
    assert looks_like_voe(stub)
    assert not looks_like_voe("<html>nada</html>")


async def test_voe_follows_js_redirect() -> None:
    final = "https://mirror.example/e/abc123"
    http = FakeHttp(
        {
            "https://voe.sx/e/abc123": (
                f"<script>window.location.href = '{final}';</script>"
            ),
            final: voe_page({"source": HLS}),
        }
    )

    sources = await VoeExtractor(http=http).extract("https://voe.sx/e/abc123")  # type: ignore[arg-type]

    assert [s.url for s in sources] == [HLS]
    assert http.calls == ["https://voe.sx/e/abc123", final]


async def test_voe_without_payload_raises() -> None:
    http = FakeHttp({EMBED: "<html>sin nada</html>"})
    with pytest.raises(ExtractorError):
        await VoeExtractor(http=http).extract(EMBED)  # type: ignore[arg-type]


async def test_bridge_prefers_voe_over_placeholder_in_html() -> None:
    http = FakeHttp(
        {
            BRIDGE_URL: f'<iframe src="{EMBED}"></iframe>',
            EMBED: voe_page({"source": HLS}),
        }
    )

    sources = await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]

    assert [s.url for s in sources] == [HLS]
    assert all("bigbuckbunny" not in s.url for s in sources)


async def test_bridge_falls_back_to_voe_by_content_on_unknown_domain() -> None:
    mirror = "https://new-rotating-domain.example/e/abc"
    http = FakeHttp(
        {
            BRIDGE_URL: f'<iframe src="{mirror}"></iframe>',
            mirror: voe_page({"source": HLS}),
        }
    )

    sources = await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]

    assert [s.url for s in sources] == [HLS]


async def test_bridge_never_returns_demo_when_only_placeholder() -> None:
    http = FakeHttp(
        {
            BRIDGE_URL: f'<iframe src="{EMBED}"></iframe>',
            EMBED: f'<script>var p="{BUNNY}";</script>',
        }
    )
    with pytest.raises(ExtractorError):
        await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]


def test_real_voe_page_decodes_and_ignores_placeholder() -> None:
    from pathlib import Path

    html = (Path(__file__).parent / "fixtures" / "voe" / "page.html").read_text()

    assert "bigbuckbunny" in html
    assert media_url(html) is None
    sources = find_sources(html)
    assert [s.type for s in sources] == ["m3u8", "mp4"]
    assert "master.m3u8" in sources[0].url
    assert all("bigbuckbunny" not in s.url for s in sources)
