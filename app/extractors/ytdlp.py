"""Extractor genérico sobre `yt-dlp` (usado como último recurso)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from typing import Any

from app.errors import ExtractorError
from app.extractors.base import WILDCARD, BaseExtractor
from app.schemas import VideoSource, VideoSourceType, VideoSubtitle

M3U8_EXTENSIONS = {"m3u8"}
MP4_EXTENSIONS = {"mp4", "m4v"}


CA_ENV_VARS = ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE")


def prefer_system_certs(environ: Mapping[str, str] | None = None) -> bool:
    """`True` si el entorno declara su propio almacén de CAs.

    `yt-dlp` confía solo en certifi por defecto. Detrás de un proxy que re-firma
    el TLS (o con `SSL_CERT_FILE` apuntando al almacén del sistema) eso falla con
    `CERTIFICATE_VERIFY_FAILED`; en ese caso hay que usar el almacén del entorno.
    """
    env = os.environ if environ is None else environ
    return any(env.get(name) for name in CA_ENV_VARS)


def _source_type(info: dict[str, Any], url: str) -> VideoSourceType:
    """Tipo de fuente según el protocolo que reporta yt-dlp y la extensión."""
    protocol = str(info.get("protocol") or "").lower()
    extension = str(info.get("ext") or "").lower()
    if "m3u8" in protocol or extension in M3U8_EXTENSIONS or ".m3u8" in url:
        return "m3u8"
    if extension in MP4_EXTENSIONS:
        return "mp4"
    return "unknown"


def _height(info: dict[str, Any]) -> int:
    try:
        return int(info.get("height") or 0)
    except (TypeError, ValueError):
        return 0


def _quality(info: dict[str, Any]) -> str:
    """Calidad legible: `1080p`, o la etiqueta que dé yt-dlp."""
    height = _height(info)
    if height:
        return f"{height}p"
    for key in ("format_note", "resolution", "format_id"):
        value = info.get(key)
        if value:
            label = str(value).strip()
            if label:
                return label
    return "auto"


def _subtitles(info: dict[str, Any]) -> list[VideoSubtitle]:
    """Subtítulos de `info["subtitles"]` (idioma → lista de pistas)."""
    default_language = str(info.get("language") or "")
    subtitles: list[VideoSubtitle] = []
    tracks = info.get("subtitles")
    if not isinstance(tracks, dict):
        return subtitles
    for language, entries in tracks.items():
        if not isinstance(entries, list):
            continue
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            url = entry.get("url")
            if not url:
                continue
            subtitles.append(
                VideoSubtitle(
                    id=f"{language}-{index}",
                    url=str(url),
                    language=str(language),
                    is_default=str(language) == default_language,
                )
            )
            break
    return subtitles


def video_sources(info: dict[str, Any]) -> list[VideoSource]:
    """Convierte la salida de yt-dlp en `VideoSource` sin duplicados."""
    formats = info.get("formats")
    if not isinstance(formats, list) or not formats:
        formats = [info] if info.get("url") else []

    subtitles = _subtitles(info)
    sources: list[VideoSource] = []
    seen_urls: set[str] = set()
    seen_qualities: set[str] = set()

    for entry in formats:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "")
        if not url or url in seen_urls:
            continue
        if str(entry.get("vcodec") or "") == "none":
            continue
        seen_urls.add(url)

        quality = _quality(entry)
        if quality in seen_qualities:
            quality = f"{quality} ({entry.get('format_id') or len(sources)})"
        seen_qualities.add(quality)

        sources.append(
            VideoSource(
                url=url,
                type=_source_type(entry, url),
                quality=quality,
                label=str(entry["format_note"]) if entry.get("format_note") else None,
                subtitles=subtitles,
            )
        )

    sources.sort(key=_height_of_source, reverse=True)
    return sources


def _height_of_source(source: VideoSource) -> int:
    """Ordena por altura cuando la calidad es de la forma `NNNp`."""
    digits = source.quality.split("p")[0]
    return int(digits) if digits.isdigit() else 0


class YtdlpExtractor(BaseExtractor):
    """Resuelve cualquier host que entienda `yt-dlp`."""

    name = "ytdlp"
    hosts = (WILDCARD,)

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Ejecuta yt-dlp fuera del bucle de eventos."""
        return await asyncio.to_thread(self._extract, url, referer)

    def _extract(self, url: str, referer: str | None) -> list[VideoSource]:
        from yt_dlp import YoutubeDL
        from yt_dlp.utils import DownloadError

        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "cachedir": False,
            "socket_timeout": self.timeout,
        }
        if prefer_system_certs():
            options["compat_opts"] = {"no-certifi"}
        if referer:
            options["http_headers"] = {"Referer": referer}

        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except DownloadError as exc:
            raise ExtractorError(f"yt-dlp no pudo resolver {url}: {exc}") from exc

        if not isinstance(info, dict):
            raise ExtractorError(f"yt-dlp no devolvió datos para {url}")
        return video_sources(info)
