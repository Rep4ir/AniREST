"""Extractor de Byse: reto PoW, playback cifrado y cadena del bridge."""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

from app.config import get_settings
from app.errors import ExtractorError
from app.extractors import byse
from app.extractors.animelatinohd import AnimelatinoBridgeExtractor
from app.extractors.byse import (
    ByseExtractor,
    decrypt_playback,
    playback_sources,
    solve_pow,
)
from app.transport.http_session import HttpResponse

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BYSE_FIXTURES = FIXTURES / "byse"


def _load(name: str) -> Any:
    return json.loads((BYSE_FIXTURES / name).read_text(encoding="utf-8"))


DETAILS = _load("details.json")
SETTINGS = _load("settings.json")
CAPTCHA = _load("captcha.json")
VERIFY = _load("verify.json")
PLAYBACK = _load("playback.json")
SOURCES = _load("sources.json")
PAGE_HTML = (BYSE_FIXTURES / "page.html").read_text(encoding="utf-8")
BRIDGE_HTML = (FIXTURES / "animelatinohd" / "bridge-byse.html").read_text(
    encoding="utf-8"
)

CODE = DETAILS["code"]
BRIDGE_URL = (
    "https://website.animelatinohd.com/v/overlord-the-sacred-kingdom-episodio-1/token"
)
PAGE_URL = f"https://byseraguci.com/e/{CODE}"
FRAME_URL = DETAILS["embed_frame_url"]
DETAILS_URL = f"https://byseraguci.com/api/videos/{CODE}/embed/details"
API = f"https://{urlparse(FRAME_URL).netloc}/api/videos/{CODE}/embed"
SOLUTION = "161230"
NODE = shutil.which(get_settings().node_binary)
needs_node = pytest.mark.skipif(NODE is None, reason="el reto necesita node")


class FakeHttp:
    """Sirve respuestas por (método, URL) y apunta lo que se le pide."""

    def __init__(self, routes: Mapping[tuple[str, str], Any]) -> None:
        self.routes = routes
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        **_ignored: Any,
    ) -> HttpResponse:
        self.calls.append((method.upper(), url, dict(headers or {})))
        try:
            payload = self.routes[(method.upper(), url)]
        except KeyError:
            raise AssertionError(f"petición inesperada: {method} {url}") from None
        body = payload if isinstance(payload, str) else json.dumps(payload)
        return HttpResponse(status=200, url=url, content=body.encode("utf-8"))

    async def get(
        self, url: str, *, headers: Mapping[str, str] | None = None, **_ignored: Any
    ) -> HttpResponse:
        return await self.request("GET", url, headers=headers)


def _routes(sources: Mapping[str, Any]) -> dict[tuple[str, str], Any]:
    return {
        ("GET", DETAILS_URL): DETAILS,
        ("GET", f"{API}/settings"): SETTINGS,
        ("POST", f"{API}/captcha"): CAPTCHA,
        ("POST", f"{API}/captcha/verify"): VERIFY,
        ("POST", f"{API}/playback"): PLAYBACK,
    }


def test_decrypt_playback_returns_captured_sources() -> None:
    assert decrypt_playback(PLAYBACK["playback"]) == SOURCES


def test_playback_sources_maps_quality_and_type() -> None:
    sources = playback_sources(SOURCES)

    assert len(sources) == 1
    assert sources[0].type == "m3u8"
    assert sources[0].quality == "Original"
    assert sources[0].url == SOURCES["sources"][0]["url"]


def test_decrypt_playback_rejects_other_algorithms() -> None:
    with pytest.raises(ExtractorError):
        decrypt_playback({"algorithm": "ROT13"})


def test_decrypt_playback_rejects_tampered_payload() -> None:
    payload = dict(PLAYBACK["playback"])
    raw = payload["payload"]
    payload["payload"] = ("A" if raw[0] != "A" else "B") + raw[1:]

    with pytest.raises(ExtractorError):
        decrypt_playback(payload)


def test_playback_sources_without_urls_raises() -> None:
    with pytest.raises(ExtractorError):
        playback_sources({"sources": []})


@needs_node
async def test_solve_pow_matches_bundle_vectors() -> None:
    assert await solve_pow("abc123", 8) == "209"
    assert await solve_pow("abc123", 12) == "209"


@needs_node
async def test_solve_pow_gives_up_when_budget_runs_out() -> None:
    with pytest.raises(ExtractorError):
        await solve_pow("abc123", 64, budget_ms=1)


async def test_solve_pow_reports_missing_node(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANIREST_NODE_BINARY", "/nonexistent/node")
    get_settings.cache_clear()
    try:
        with pytest.raises(ExtractorError):
            await solve_pow("abc123", 8)
    finally:
        monkeypatch.delenv("ANIREST_NODE_BINARY")
        get_settings.cache_clear()


async def test_extract_walks_the_whole_api(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_solve(nonce: str, difficulty: int, **_kwargs: Any) -> str:
        assert nonce == CAPTCHA["pow_nonce"]
        assert difficulty == CAPTCHA["pow_difficulty"]
        return SOLUTION

    monkeypatch.setattr(byse, "solve_pow", fake_solve)
    http = FakeHttp(_routes(SOURCES))

    sources = await ByseExtractor(http=http).extract(PAGE_URL, referer=BRIDGE_URL)  # type: ignore[arg-type]

    assert [source.url for source in sources] == [SOURCES["sources"][0]["url"]]
    assert [call[:2] for call in http.calls] == [
        ("GET", DETAILS_URL),
        ("GET", f"{API}/settings"),
        ("POST", f"{API}/captcha"),
        ("POST", f"{API}/captcha/verify"),
        ("POST", f"{API}/playback"),
    ]
    embed_headers = http.calls[1][2]
    assert embed_headers["X-Embed-Origin"] == "website.animelatinohd.com"
    assert embed_headers["X-Embed-Referer"] == BRIDGE_URL
    assert embed_headers["X-Embed-Parent"] == PAGE_URL
    assert http.calls[4][2]["X-Captcha-Token"] == VERIFY["token"]
    assert http.calls[4][2]["Origin"] == f"https://{urlparse(FRAME_URL).netloc}"


async def test_extract_skips_captcha_when_not_required(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_challenge(*_args: Any, **_kwargs: Any) -> str:
        raise AssertionError("no debería resolver ningún reto")

    monkeypatch.setattr(byse, "solve_pow", no_challenge)
    http = FakeHttp(
        {
            ("GET", DETAILS_URL): DETAILS,
            ("GET", f"{API}/settings"): {**SETTINGS, "captcha_required": False},
            ("POST", f"{API}/playback"): PLAYBACK,
        }
    )

    sources = await ByseExtractor(http=http).extract(PAGE_URL)  # type: ignore[arg-type]

    assert sources
    assert [call[0] for call in http.calls] == ["GET", "GET", "POST"]
    assert "X-Captcha-Token" not in http.calls[-1][2]
    assert http.calls[-1][2]["X-Embed-Origin"] == "byseraguci.com"


async def test_extract_without_frame_url_raises() -> None:
    http = FakeHttp({("GET", DETAILS_URL): {"code": CODE}})

    with pytest.raises(ExtractorError):
        await ByseExtractor(http=http).extract(PAGE_URL)  # type: ignore[arg-type]


async def test_bridge_delegates_byse_iframes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_solve(*_args: Any, **_kwargs: Any) -> str:
        return SOLUTION

    monkeypatch.setattr(byse, "solve_pow", fake_solve)
    http = FakeHttp(
        {
            ("GET", BRIDGE_URL): BRIDGE_HTML,
            ("GET", PAGE_URL): PAGE_HTML,
            **_routes(SOURCES),
        }
    )

    sources = await AnimelatinoBridgeExtractor(http=http).extract(BRIDGE_URL)  # type: ignore[arg-type]

    assert len(sources) == 1
    assert sources[0].type == "m3u8"
    assert sources[0].url == SOURCES["sources"][0]["url"]
