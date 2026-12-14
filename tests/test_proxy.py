"""Proxy firmado: firma, caducidad, Range y reescritura HLS."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.api.proxy import proxy_server, rewrite_playlist, should_proxy, sign
from app.config import AppSettings, get_settings
from app.main import create_app
from app.schemas import EpisodeServer, VideoSource
from app.transport.http_session import HttpStream

BASE = "https://anirest.example"
SETTINGS = AppSettings(
    proxy_base_url=BASE, proxy_secret="secreto", proxy_hosts="tnmr.org,streamtape.com"
)
MASTER = (
    '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
    "#EXT-X-STREAM-INF:BANDWIDTH=1\nlow/index.m3u8\n"
)


class FakeHttp:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status, self.headers, self.body = status, headers, body
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.closed = False

    async def open_stream(self, url: str, *, headers: dict[str, str]) -> HttpStream:
        self.calls.append((url, dict(headers)))

        async def chunks() -> AsyncIterator[bytes]:
            yield self.body

        async def close() -> None:
            self.closed = True

        return HttpStream(self.status, self.headers, chunks(), close)


@pytest.fixture
def proxied(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ANIREST_PROXY_BASE_URL", BASE)
    monkeypatch.setenv("ANIREST_PROXY_SECRET", "secreto")
    monkeypatch.delenv("ANIREST_REDIS_URL", raising=False)
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        yield client
    get_settings.cache_clear()


def _path(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


def test_should_proxy_matches_subdomains_only() -> None:
    assert should_proxy(SETTINGS, "https://x.tnmr.org/get_video")
    assert not should_proxy(SETTINGS, "https://tnmr.org.evil.example/a")
    assert not should_proxy(AppSettings(), "https://x.tnmr.org/a")


def test_proxy_server_rewrites_only_listed_hosts() -> None:
    server = EpisodeServer(
        server="SUB",
        headers={"Referer": "https://site/"},
        video_sources=[
            VideoSource(url="https://a.tnmr.org/v.mp4", type="mp4", quality="1"),
            VideoSource(url="https://cdn.ok/v.m3u8", type="m3u8", quality="2"),
        ],
    )
    out = proxy_server(SETTINGS, server)
    assert out.video_sources[0].url.startswith(f"{BASE}/stream/proxy?")
    assert out.video_sources[1].url == "https://cdn.ok/v.m3u8"
    assert out.video_sources[0].type == "mp4"


def test_rewrite_playlist_wraps_children_and_keys() -> None:
    text = rewrite_playlist(MASTER, "https://cdn.ok/path/master.m3u8", SETTINGS, "")
    assert text.startswith("#EXTM3U")
    assert "low/index.m3u8" not in text
    assert text.count(f"{BASE}/stream/proxy?") == 2
    assert 'URI="' + BASE in text


def test_proxy_rejects_bad_signature(proxied: TestClient) -> None:
    link = sign(get_settings(), "https://a.tnmr.org/v.mp4")
    assert proxied.get(_path(link).replace("s=", "s=0")).status_code == 403


def test_proxy_rejects_expired_link(proxied: TestClient) -> None:
    settings = get_settings().model_copy(update={"proxy_link_ttl": -10})
    assert (
        proxied.get(_path(sign(settings, "https://a.tnmr.org/v.mp4"))).status_code
        == 403
    )


def test_proxy_rejects_tampered_url(proxied: TestClient) -> None:
    link = sign(get_settings(), "https://a.tnmr.org/v.mp4")
    query = parse_qs(urlsplit(link).query)
    other = sign(get_settings(), "http://127.0.0.1/admin")
    query["u"] = parse_qs(urlsplit(other).query)["u"]
    response = proxied.get("/stream/proxy", params={k: v[0] for k, v in query.items()})
    assert response.status_code == 403


def test_proxy_disabled_without_secret(client: TestClient) -> None:
    assert client.get("/stream/proxy?u=a&e=1&s=b").status_code == 404


def test_proxy_forwards_range_and_referer(proxied: TestClient) -> None:
    fake = FakeHttp(
        206, {"content-type": "video/mp4", "content-range": "bytes 0-3/10"}, b"abcd"
    )
    proxied.app.state.http = fake  # type: ignore[attr-defined]
    link = sign(get_settings(), "https://a.tnmr.org/v.mp4", "https://site/")

    response = proxied.get(_path(link), headers={"Range": "bytes=0-3"})

    assert response.status_code == 206
    assert response.content == b"abcd"
    assert response.headers["content-range"] == "bytes 0-3/10"
    assert fake.calls == [
        ("https://a.tnmr.org/v.mp4", {"Range": "bytes=0-3", "Referer": "https://site/"})
    ]
    assert fake.closed


def test_proxy_rewrites_hls_playlist(proxied: TestClient) -> None:
    fake = FakeHttp(200, {"content-type": "application/x-mpegURL"}, MASTER.encode())
    proxied.app.state.http = fake  # type: ignore[attr-defined]
    link = sign(get_settings(), "https://cdn.ok/path/master.m3u8")

    response = proxied.get(_path(link))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert response.text.count(f"{BASE}/stream/proxy?") == 2
    assert fake.closed


def test_link_expiry_is_in_the_future() -> None:
    link = sign(SETTINGS, "https://a.tnmr.org/v.mp4")
    assert int(parse_qs(urlsplit(link).query)["e"][0]) > time.time()


def test_proxy_answers_head_without_upstream(proxied: TestClient) -> None:
    fake = FakeHttp(200, {}, b"")
    proxied.app.state.http = fake  # type: ignore[attr-defined]
    link = sign(get_settings(), "https://cdn.ok/path/master.m3u8")

    response = proxied.head(_path(link))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert fake.calls == []


def test_proxy_referer_override() -> None:
    settings = AppSettings(
        proxy_base_url=BASE,
        proxy_secret="s",
        proxy_hosts="*",
        proxy_referer="https://luplaylu.com/",
    )
    server = EpisodeServer(
        server="CAST",
        headers={"Referer": "https://site/"},
        video_sources=[
            VideoSource(url="https://a.tnmr.org/m.m3u8", type="m3u8", quality="1")
        ],
    )
    link = proxy_server(settings, server).video_sources[0].url
    r = parse_qs(urlsplit(link).query)["r"][0]
    assert r == "aHR0cHM6Ly9sdXBsYXlsdS5jb20v"
