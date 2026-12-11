"""Extractores: registro, mapeo de yt-dlp y sustitución de embeds."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import yt_dlp
from yt_dlp.utils import DownloadError

from app.errors import ExtractorError
from app.extractors.base import EXTRACTORS, WILDCARD, BaseExtractor
from app.extractors.resolver import StreamResolver
from app.extractors.ytdlp import YtdlpExtractor, prefer_system_certs, video_sources
from app.schemas import EpisodeServer, VideoSource


class FakeExtractor(BaseExtractor):
    """Extractor controlado por el test; sin `name` para no registrarse."""

    name = ""
    hosts: tuple[str, ...] = ("voe.sx",)

    def __init__(
        self,
        sources: list[VideoSource] | None = None,
        hosts: tuple[str, ...] = ("voe.sx",),
    ) -> None:
        super().__init__()
        self.sources = sources if sources is not None else []
        self.hosts = hosts
        self.calls: list[tuple[str, str | None]] = []

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        self.calls.append((url, referer))
        return self.sources


@pytest.fixture
def registered() -> Iterator[type[BaseExtractor]]:
    """Clase registrada de verdad, retirada al terminar el test."""

    class Dummy(BaseExtractor):
        name = "dummy-host"
        hosts = ("dummy.local",)

        async def extract(
            self, url: str, referer: str | None = None
        ) -> list[VideoSource]:
            return []

    yield Dummy
    EXTRACTORS.remove(Dummy)


def test_subclass_registers_itself(registered: type[BaseExtractor]) -> None:
    assert registered in EXTRACTORS


def test_plain_class_does_not_register() -> None:
    class Anon(BaseExtractor):
        name = ""

        async def extract(
            self, url: str, referer: str | None = None
        ) -> list[VideoSource]:
            return []

    assert Anon not in EXTRACTORS


def test_matches_subdomains_only() -> None:
    extractor = FakeExtractor()

    assert extractor.matches("https://voe.sx/e/abc")
    assert extractor.matches("https://cdn.voe.sx/e/abc")
    assert not extractor.matches("https://notvoe.sx/e/abc")
    assert not extractor.matches("https://voe.sx.evil.example/e/abc")
    assert not extractor.matches("no-es-una-url")


def test_wildcard_matches_anything() -> None:
    extractor = FakeExtractor(hosts=(WILDCARD,))

    assert extractor.is_wildcard
    assert extractor.matches("https://cualquier.host/video")


def test_resolver_prefers_specific_extractor() -> None:
    wildcard = FakeExtractor(hosts=(WILDCARD,))
    specific = FakeExtractor()
    resolver = StreamResolver([wildcard, specific])

    assert resolver.find("https://voe.sx/e/abc") is specific
    assert resolver.find("https://otro.host/x") is wildcard


async def test_resolver_without_extractor_raises() -> None:
    resolver = StreamResolver([FakeExtractor()])

    with pytest.raises(ExtractorError, match="No hay extractor"):
        await resolver.resolve("https://otro.host/x")


async def test_resolve_raises_when_extractor_finds_nothing() -> None:
    resolver = StreamResolver([FakeExtractor(sources=[])])

    with pytest.raises(ExtractorError, match="no encontró vídeo"):
        await resolver.resolve("https://voe.sx/e/abc")


async def test_resolve_passes_url_and_referer() -> None:
    extractor = FakeExtractor(
        sources=[VideoSource(url="https://cdn/x.m3u8", type="m3u8", quality="1080p")]
    )
    resolver = StreamResolver([extractor])

    sources = await resolver.resolve("https://voe.sx/e/abc", "https://site/")

    assert extractor.calls == [("https://voe.sx/e/abc", "https://site/")]
    assert sources[0].quality == "1080p"


def test_video_sources_maps_and_sorts_formats() -> None:
    info: dict[str, Any] = {
        "language": "es",
        "formats": [
            {
                "url": "https://cdn/720.mp4",
                "ext": "mp4",
                "height": 720,
                "vcodec": "avc1",
            },
            {
                "url": "https://cdn/master.m3u8",
                "ext": "mp4",
                "protocol": "m3u8_native",
                "height": 1080,
                "vcodec": "avc1",
                "format_note": "HLS",
            },
            {"url": "https://cdn/audio.m4a", "ext": "m4a", "vcodec": "none"},
            {"url": "https://cdn/720.mp4", "ext": "mp4", "height": 720},
        ],
        "subtitles": {"es": [{"url": "https://cdn/es.vtt", "ext": "vtt"}]},
    }

    sources = video_sources(info)

    assert [source.quality for source in sources] == ["1080p", "720p"]
    assert sources[0].type == "m3u8"
    assert sources[1].type == "mp4"
    assert sources[0].subtitles[0].language == "es"
    assert sources[0].subtitles[0].is_default is True


def test_video_sources_dedupes_quality() -> None:
    info: dict[str, Any] = {
        "formats": [
            {
                "url": "https://cdn/a.mp4",
                "ext": "mp4",
                "height": 720,
                "format_id": "18",
            },
            {
                "url": "https://cdn/b.mp4",
                "ext": "mp4",
                "height": 720,
                "format_id": "22",
            },
        ]
    }

    qualities = [source.quality for source in video_sources(info)]

    assert qualities == ["720p", "720p (22)"]


def test_video_sources_handles_single_url_info() -> None:
    info: dict[str, Any] = {"url": "https://cdn/video.m3u8", "ext": "mp4"}

    sources = video_sources(info)

    assert len(sources) == 1
    assert sources[0].type == "m3u8"
    assert sources[0].quality == "auto"


async def test_ytdlp_extractor_uses_referer(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeYDL:
        def __init__(self, options: dict[str, Any]) -> None:
            captured.update(options)

        def __enter__(self) -> FakeYDL:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = True) -> dict[str, Any]:
            return {"url": "https://cdn/v.mp4", "ext": "mp4", "height": 480}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)

    sources = await YtdlpExtractor().extract("https://host/e/1", "https://site/")

    assert captured["http_headers"] == {"Referer": "https://site/"}
    assert captured["skip_download"] is True
    assert sources[0].quality == "480p"


def test_prefer_system_certs_when_env_declares_bundle() -> None:
    assert prefer_system_certs({"SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt"})
    assert prefer_system_certs({"CURL_CA_BUNDLE": "/ruta.pem"})
    assert not prefer_system_certs({})


async def test_ytdlp_extractor_uses_system_certs_when_declared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeYDL:
        def __init__(self, options: dict[str, Any]) -> None:
            captured.update(options)

        def __enter__(self) -> FakeYDL:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = True) -> dict[str, Any]:
            return {"url": "https://cdn/v.mp4", "ext": "mp4", "height": 480}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setenv("SSL_CERT_FILE", "/etc/ssl/certs/ca-certificates.crt")

    await YtdlpExtractor().extract("https://host/e/1")

    assert captured["compat_opts"] == {"no-certifi"}


async def test_ytdlp_extractor_wraps_download_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenYDL:
        def __init__(self, options: dict[str, Any]) -> None:
            pass

        def __enter__(self) -> BrokenYDL:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = True) -> dict[str, Any]:
            raise DownloadError("unsupported url")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", BrokenYDL)

    with pytest.raises(ExtractorError, match="no pudo resolver"):
        await YtdlpExtractor().extract("https://host/e/1")


async def test_resolve_server_replaces_unknown_sources() -> None:
    extractor = FakeExtractor(
        sources=[VideoSource(url="https://cdn/real.m3u8", type="m3u8", quality="720p")]
    )
    resolver = StreamResolver([extractor])
    server = EpisodeServer(
        server="LAT",
        headers={"Referer": "https://site/"},
        video_sources=[
            VideoSource(url="https://voe.sx/e/abc", type="unknown", quality="LAT Voe")
        ],
    )

    resolved = await resolver.resolve_server(server)

    assert [source.url for source in resolved.video_sources] == [
        "https://cdn/real.m3u8"
    ]
    assert extractor.calls == [("https://voe.sx/e/abc", "https://site/")]


async def test_resolve_server_keeps_source_when_extractor_fails() -> None:
    class Broken(FakeExtractor):
        async def extract(
            self, url: str, referer: str | None = None
        ) -> list[VideoSource]:
            raise ExtractorError("boom")

    resolver = StreamResolver([Broken()])
    server = EpisodeServer(
        server="LAT",
        video_sources=[
            VideoSource(url="https://voe.sx/e/abc", type="unknown", quality="LAT Voe")
        ],
    )

    resolved = await resolver.resolve_server(server)

    assert [source.url for source in resolved.video_sources] == [
        "https://voe.sx/e/abc"
    ]


async def test_resolve_server_skips_known_types() -> None:
    extractor = FakeExtractor(
        sources=[VideoSource(url="https://cdn/otra", type="m3u8", quality="720p")]
    )
    resolver = StreamResolver([extractor])
    server = EpisodeServer(
        server="LAT",
        video_sources=[
            VideoSource(url="https://voe.sx/e/abc", type="m3u8", quality="1080p")
        ],
    )

    resolved = await resolver.resolve_server(server)

    assert resolved.video_sources[0].url == "https://voe.sx/e/abc"
    assert extractor.calls == []
