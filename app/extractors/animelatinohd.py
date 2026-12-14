"""Cadena de animelatinohd: bridge → iframe del reproductor → `master.m3u8`.

La página del bridge (`website.animelatinohd.com/v/...`) es solo un envoltorio con
un `iframe` hacia el reproductor. Hay dos familias: LuluStream (`lplaygo.com`,
que redirige a `luplaylu.com`), que sirve el `.m3u8` dentro de un script
empaquetado con el *packer* de Dean Edwards, y Byse (`byseraguci.com`), una SPA
sin vídeo en el HTML que resuelve su propio extractor.

Capturas reales del 2026-12-11 en `tests/fixtures/animelatinohd/bridge.html`,
`bridge-byse.html`, `tests/fixtures/lulustream/player.html` y
`tests/fixtures/byse/page.html`.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from app.errors import ExtractorError
from app.extractors.base import EXTRACTORS, WILDCARD, BaseExtractor
from app.schemas import VideoSource, VideoSourceType

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

BRIDGE_REFERER = "https://www.animelatinohd.com/"
MAX_IFRAMES = 3

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

IFRAME_RE = re.compile(r"""<iframe[^>]+src=["']([^"']+)["']""", re.I)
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
    """Número en base `base` (hasta 62) o `None` si no es válido."""
    number = 0
    for char in value:
        digit = ALPHABET.find(char)
        if digit < 0 or digit >= base:
            return None
        number = number * base + digit
    return number


def unpack(script: str) -> str:
    """Desempaqueta el *packer* de Dean Edwards; sin *packer* devuelve el texto."""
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
    """`True` si la URL es un vídeo de muestra (placeholder del reproductor)."""
    lowered = url.lower()
    return any(marker in lowered for marker in DEMO_MARKERS)


def media_url(html: str) -> str | None:
    """URL de vídeo del `file:` del reproductor, o la primera que aparezca.

    Ignora los vídeos de muestra que los reproductores llevan en el HTML antes de
    cargar el real; si solo hay de esos devuelve `None`.
    """
    plain = unpack(html)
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
    """Una sola fuente, con el tipo que delata la extensión."""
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
    """Prueba los extractores concretos que reconocen el iframe."""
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
    """Reproductor LuluStream: saca el `.m3u8` del script empaquetado."""

    name = "lulustream"
    hosts = ("lplaygo.com", "luplaylu.com", "lulustream.com")

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Pide la página del reproductor y devuelve su fuente."""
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
    """Bridge de animelatinohd: sigue el `iframe` y resuelve el reproductor."""

    name = "animelatinohd-bridge"
    hosts = ("website.animelatinohd.com",)

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Abre el bridge, entra en el `iframe` y busca el vídeo."""
        http = _require_http(self)
        response = await http.get(url, headers={"Referer": referer or BRIDGE_REFERER})
        if not response.ok:
            raise ExtractorError(
                f"El bridge respondió {response.status} (¿enlace caducado?)"
            )
        iframes = [
            src for src in IFRAME_RE.findall(response.text) if src.startswith("http")
        ]
        if not iframes:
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
            from app.extractors.voe import find_sources, looks_like_voe

            if looks_like_voe(player.text):
                sources = find_sources(player.text)
                if sources:
                    logger.info("voe (por contenido) resolvió %s", iframe)
                    return sources
        raise ExtractorError(
            "Ningún reproductor del bridge dio una URL de vídeo "
            f"(probados: {', '.join(played)})"
        )
