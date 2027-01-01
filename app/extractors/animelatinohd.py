"""Cadena de animelatinohd: bridge → iframe del reproductor → `master.m3u8`.

El bridge (`website.animelatinohd.com/v/...`) está detrás de Cloudflare y, desde
el rediseño en Next.js App Router, el `<iframe>` se crea en cliente. Por eso se
pide a Byparr el DOM renderizado cuando el HTML estático no trae iframe.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from app.errors import ExtractorError
from app.extractors.base import EXTRACTORS, WILDCARD, BaseExtractor
from app.schemas import VideoSource, VideoSourceType

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

BRIDGE_REFERER = "https://www.animelatinohd.com/"
MAX_IFRAMES = 5

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

IFRAME_TAG_RE = re.compile(
    r"""<iframe\b[^>]*?\bsrc\s*=\s*(?:"([^"]+)"|'([^']+)'|([^\s>]+))""",
    re.I | re.S,
)
ESCAPED_IFRAME_RE = re.compile(
    r"""<iframe[^>]*?src\s*=\s*\\?["'](https?://[^"'\\]+)""",
    re.I | re.S,
)
VOE_EMBED_RE = re.compile(
    r"""https?://[^"'\\\s<>]+/e/[A-Za-z0-9_-]+""",
    re.I,
)
PLAYER_URL_RE = re.compile(
    r"""https?://[^"'\\\s<>]+(?:byseraguci\.com|lplaygo\.com|luplaylu\.com|lulustream\.com|brittanytotalunder\.com)[^"'\\\s<>]*""",
    re.I,
)
PACKED_RE = re.compile(
    r"eval\(function\(p,a,c,k,e,d\).*?\}\('(.+?)',(\d+),(\d+),'(.*?)'\.split\('\|'\)",
    re.S,
)
FILE_RE = re.compile(r"""file\s*:\s*["'](https?://[^"']+)["']""")
MEDIA_RE = re.compile(r"""https?://[^"'\s<>\\]+\.(?:m3u8|mp4)[^"'\s<>\\]*""")

DEMO_MARKERS = (
    "test-videos.co.uk",
    "bigbuckbunny",
    "big_buck_bunny",
    "sample-videos.com",
    "/demo/",
    "w3schools.com",
)

logger = logging.getLogger(__name__)


def _decode(value: str, base: int) -> int | None:
    number = 0
    for char in value:
        digit = ALPHABET.find(char)
        if digit < 0 or digit >= base:
            return None
        number = number * base + digit
    return number


def unpack(script: str) -> str:
    match = PACKED_RE.search(script)
    if match is None:
        return script
    words = match.group(4).split("|")
    base = int(match.group(2))

    def replace(word: re.Match[str]) -> str:
        index = _decode(word.group(0), base)
        if index is None or index >= len(words) or not words[index]:
            return word.group(0)
        return words[index]

    return re.sub(r"\b\w+\b", replace, match.group(1))


def is_demo(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in DEMO_MARKERS)


def extract_iframes(html: str, base_url: str) -> list[str]:
    """Extrae URLs de iframe del HTML o de payloads JSON/Next.js."""
    html = html.replace("\\/", "/").replace("\\u0026", "&")
    found: list[str] = []

    def add(src: str | None) -> None:
        if not src:
            return
        src = src.strip()
        if not src or src.startswith(("javascript:", "about:", "data:")):
            return
        if "cloudflare.com" in src or "challenge-platform" in src:
            return
        if src.startswith("//"):
            src = "https:" + src
        full = urljoin(base_url, src)
        if full.startswith("http") and full not in found:
            found.append(full)

    for match in IFRAME_TAG_RE.finditer(html):
        add(match.group(1) or match.group(2) or match.group(3))

    if not found:
        for match in ESCAPED_IFRAME_RE.finditer(html):
            add(match.group(1))

    if not found:
        for match in PLAYER_URL_RE.finditer(html):
            add(match.group(0))

    if not found:
        for match in VOE_EMBED_RE.finditer(html):
            add(match.group(0))

    return found


def media_url(html: str) -> str | None:
    plain = unpack(html).replace("\\/", "/")
    files = [url for url in FILE_RE.findall(plain) if not is_demo(url)]
    for url in files:
        if ".m3u8" in url or ".mp4" in url:
            return url
    if files:
        return files[0]
    for found in MEDIA_RE.finditer(plain):
        if not is_demo(found.group(0)):
            return found.group(0)
    return None


def _source_type(url: str) -> VideoSourceType:
    return "m3u8" if ".m3u8" in url else "mp4"


def _sources(url: str, label: str | None = None) -> list[VideoSource]:
    return [
        VideoSource(
            url=url,
            type=_source_type(url),
            quality="auto",
            label=label,
        )
    ]


async def _delegate(
    iframe: str, referer: str, source: BaseExtractor
) -> list[VideoSource]:
    for extractor_cls in EXTRACTORS:
        if isinstance(source, extractor_cls) or not extractor_cls.name:
            continue
        if WILDCARD in extractor_cls.hosts:
            continue
        candidate = extractor_cls(timeout=source.timeout, http=source.http)
        if not candidate.matches(iframe):
            continue
        try:
            sources = await candidate.extract(iframe, referer=referer)
        except ExtractorError as error:
            logger.debug("%s no resolvió %s: %s", extractor_cls.name, iframe, error)
            continue
        if sources:
            logger.info("%s resolvió %s", extractor_cls.name, iframe)
            return sources
        logger.debug("%s no devolvió fuentes para %s", extractor_cls.name, iframe)
    return []


def _require_http(extractor: BaseExtractor) -> HttpSession:
    if extractor.http is None:
        raise ExtractorError(
            f"El extractor '{extractor.name}' necesita una HttpSession"
        )
    return extractor.http


class LuluStreamExtractor(BaseExtractor):
    name = "lulustream"
    hosts = ("lplaygo.com", "luplaylu.com", "lulustream.com")

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        http = _require_http(self)
        headers = {"Referer": referer} if referer else None
        response = await http.get(url, headers=headers)
        if not response.ok:
            raise ExtractorError(f"El reproductor respondió {response.status}")
        found = media_url(response.text)
        if not found:
            raise ExtractorError("El reproductor no trae ninguna URL de vídeo")
        return _sources(found)


class AnimelatinoBridgeExtractor(BaseExtractor):
    name = "animelatinohd-bridge"
    hosts = ("website.animelatinohd.com",)

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        http = _require_http(self)
        ref = referer or BRIDGE_REFERER

        html: str | None = None
        try:
            response = await http.get(url, headers={"Referer": ref})
            if response.ok:
                html = response.text
                logger.info("Bridge HTTP directo (%d bytes)", len(html))
            else:
                logger.debug("Bridge respondió %s", response.status)
        except Exception as exc:
            logger.debug("Bridge GET falló: %s", exc)

        iframes = extract_iframes(html or "", url)

        if not iframes:
            fetch_rendered = getattr(http, "fetch_rendered", None)
            rendered = None
            if callable(fetch_rendered):
                try:
                    rendered = await fetch_rendered(url)
                except Exception as exc:
                    logger.warning("Byparr no pudo renderizar el bridge: %s", exc)
            else:
                logger.warning("HttpSession no tiene fetch_rendered()")

            if rendered:
                html = rendered
                iframes = extract_iframes(html, url)
                logger.info("Iframes tras render Byparr: %s", iframes)

        if not iframes:
            snippet = (html or "")[:500].replace("\n", " ")
            logger.error("Bridge sin iframe. HTML snippet: %s", snippet)
            raise ExtractorError("El bridge no trae ningún iframe")

        played: list[str] = []
        for iframe in iframes[:MAX_IFRAMES]:
            played.append(urlparse(iframe).hostname or iframe)
            sources = await _delegate(iframe, url, self)
            if sources:
                return sources

            player = await http.get(iframe, headers={"Referer": url})
            if not player.ok:
                logger.debug("iframe %s respondió %s", iframe, player.status)
                continue

            found = media_url(player.text)
            if found:
                logger.info("media_url resolvió %s", iframe)
                return _sources(found)

            try:
                from app.extractors.voe import (
                    VoeExtractor,
                    find_sources,
                    looks_like_voe,
                )
            except ImportError:
                VoeExtractor = None  # type: ignore
                find_sources = None  # type: ignore
                looks_like_voe = None  # type: ignore

            if VoeExtractor is not None and (
                "/e/" in iframe
                or "brittanytotalunder.com" in iframe
                or (looks_like_voe and looks_like_voe(player.text))
            ):
                try:
                    voe = VoeExtractor(timeout=self.timeout, http=self.http)
                    voe_sources = await voe.extract(iframe, referer=url)
                    if voe_sources:
                        logger.info("voe resolvió %s", iframe)
                        return voe_sources
                except ExtractorError as exc:
                    logger.debug("voe no resolvió %s: %s", iframe, exc)

            if looks_like_voe and looks_like_voe(player.text):
                sources = find_sources(player.text)  # type: ignore
                if sources:
                    logger.info("voe (por contenido) resolvió %s", iframe)
                    return sources

        raise ExtractorError(
            "Ningún reproductor del bridge dio una URL de vídeo "
            f"(probados: {', '.join(played)})"
        )