"""Cadena de animelatinohd: bridge → iframe del reproductor → `master.m3u8`.

La página del bridge (`website.animelatinohd.com/v/...`) es solo un envoltorio con
un `iframe` hacia el reproductor. Hay dos familias: LuluStream (`lplaygo.com`,
que redirige a `luplaylu.com`), que sirve el `.m3u8` dentro de un script
empaquetado con el *packer* de Dean Edwards, y Byse (`byseraguci.com`), una SPA
sin vídeo en el HTML que resuelve su propio extractor.

El bridge está detrás de Cloudflare y, desde el rediseño en Next.js App Router,
el iframe puede renderizarse en cliente. Por eso se pide primero a Byparr
(FlareSolverr-compatible) para obtener el HTML renderizado o cookies válidas.
"""

from __future__ import annotations

import importlib
import logging
import os
import re
from typing import TYPE_CHECKING
from urllib.parse import urljoin, urlparse

from app.errors import ExtractorError
from app.extractors.base import EXTRACTORS, WILDCARD, BaseExtractor
from app.schemas import VideoSource, VideoSourceType

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None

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

CF_CHALLENGE_MARKERS = (
    "cf-challenge",
    "Just a moment",
    "challenge-platform",
    "orchestrate/chl_page",
    "__CF$cv$params",
)

logger = logging.getLogger(__name__)


def _get_byparr_url() -> str | None:
    """URL de Byparr/FlareSolverr desde entorno o settings."""
    for key in ("ANIREST_BYPARR_URL", "BYPARR_URL", "FLARESOLVERR_URL"):
        val = os.getenv(key)
        if val:
            return val.rstrip("/")

    for mod_name in ("app.config", "app.settings", "app.core.config"):
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        settings = getattr(mod, "settings", None)
        if settings is None:
            continue
        try:
            data = settings.model_dump()  # pydantic v2
        except Exception:
            data = vars(settings)
        for key in (
            "byparr_url",
            "ANIREST_BYPARR_URL",
            "BYPARR_URL",
            "flaresolverr_url",
        ):
            val = data.get(key)
            if val:
                return str(val).rstrip("/")
        for attr in ("byparr_url", "ANIREST_BYPARR_URL", "BYPARR_URL"):
            val = getattr(settings, attr, None)
            if val:
                return str(val).rstrip("/")
    return None


def _get_byparr_timeout(default: float = 60.0) -> float:
    for key in ("ANIREST_BYPARR_TIMEOUT", "BYPARR_TIMEOUT"):
        val = os.getenv(key)
        if val:
            try:
                return float(val)
            except ValueError:
                pass
    try:
        mod = importlib.import_module("app.config")
        settings = getattr(mod, "settings", None)
        if settings is not None:
            for attr in ("byparr_timeout", "ANIREST_BYPARR_TIMEOUT"):
                val = getattr(settings, attr, None)
                if val:
                    return float(val)
    except Exception:
        pass
    return default


def _is_cf_challenge(html: str | None) -> bool:
    if not html:
        return False
    return any(marker in html for marker in CF_CHALLENGE_MARKERS)


async def _call_byparr(base: str, payload: dict, timeout: float) -> dict | None:
    """POST a Byparr `/v1`; devuelve el JSON o `None`."""
    try:
        if httpx is None:
            logger.warning("httpx no está instalado; no se puede llamar a Byparr")
            return None
        async with httpx.AsyncClient(timeout=timeout + 10) as client:
            resp = await client.post(f"{base}/v1", json=payload)
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        logger.debug("Byparr falló: %s", exc)
        return None


async def _byparr_get(
    url: str,
    referer: str,
    timeout: float,
) -> tuple[str | None, list[dict] | None, str | None]:
    """Pide una URL a Byparr y devuelve `(html, cookies, user_agent)`."""
    base = _get_byparr_url()
    if not base:
        logger.warning("Byparr no está configurado (ANIREST_BYPARR_URL)")
        return None, None, None

    max_timeout_ms = max(int(_get_byparr_timeout() * 1000), 15000)
    payload = {
        "cmd": "request.get",
        "url": url,
        "maxTimeout": max_timeout_ms,
        "headers": {"Referer": referer},
        "returnOnlyCookies": False,
    }
    data = await _call_byparr(base, payload, _get_byparr_timeout())

    if data is None or data.get("status") != "ok":
        payload.pop("headers", None)
        data = await _call_byparr(base, payload, _get_byparr_timeout())

    if data is None or data.get("status") != "ok":
        if data:
            logger.warning(
                "Byparr status=%s message=%s",
                data.get("status"),
                data.get("message"),
            )
        return None, None, None

    solution = data.get("solution") or {}
    html = solution.get("response")
    if _is_cf_challenge(html):
        logger.warning("Byparr devolvió una página de challenge de Cloudflare")
        html = None
    if html:
        logger.info("Byparr devolvió HTML (%d bytes)", len(html))
    return html, solution.get("cookies"), solution.get("userAgent")


def _cookie_header(cookies: list[dict] | None) -> str:
    if not cookies:
        return ""
    parts = []
    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        if name and value is not None:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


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

        html: str | None = None
        if response.ok and not _is_cf_challenge(response.text):
            html = response.text
        else:
            logger.debug("LuluStream respondió %s, probando Byparr", response.status)
            html, _, _ = await _byparr_get(url, referer or BRIDGE_REFERER, self.timeout)

        if not html:
            raise ExtractorError(f"El reproductor respondió {response.status}")

        found = media_url(html)
        if not found:
            byparr_html, _, _ = await _byparr_get(
                url, referer or BRIDGE_REFERER, self.timeout
            )
            if byparr_html:
                found = media_url(byparr_html)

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
        cookies: list[dict] | None = None
        user_agent: str | None = None

        byparr_html, cookies, user_agent = await _byparr_get(url, ref, self.timeout)
        if byparr_html:
            html = byparr_html

        if html is None:
            response = await http.get(url, headers={"Referer": ref})
            if not response.ok:
                raise ExtractorError(
                    f"El bridge respondió {response.status} (¿enlace caducado?)"
                )
            if _is_cf_challenge(response.text):
                logger.warning(
                    "El bridge devolvió un challenge de Cloudflare sin Byparr disponible"
                )
                raise ExtractorError(
                    "El bridge exige challenge de Cloudflare y Byparr no está configurado"
                )
            html = response.text
            logger.info("Bridge obtenido vía HTTP directo (%d bytes)", len(html))

        iframes = extract_iframes(html, url)
        logger.info("Iframes encontrados en el bridge: %s", iframes)

        if not iframes and cookies is not None and byparr_html is not None:
            cookie_header = _cookie_header(cookies)
            headers = {"Referer": ref}
            if user_agent:
                headers["User-Agent"] = user_agent
            if cookie_header:
                headers["Cookie"] = cookie_header
            try:
                response2 = await http.get(url, headers=headers)
                if response2.ok:
                    iframes2 = extract_iframes(response2.text, url)
                    if iframes2:
                        iframes = iframes2
                        html = response2.text
                        logger.info("Bridge obtenido vía HTTP con cookies de Byparr")
            except Exception as exc:
                logger.debug("Reintento con cookies de Byparr falló: %s", exc)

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

            player_html: str | None = None
            player = await http.get(iframe, headers={"Referer": url})
            if player.ok and not _is_cf_challenge(player.text):
                player_html = player.text
            else:
                logger.debug("iframe %s respondió %s, probando Byparr", iframe, player.status)
                player_html, _, _ = await _byparr_get(iframe, url, self.timeout)

            if not player_html:
                continue

            found = media_url(player_html)
            if found:
                logger.info("media_url resolvió %s", iframe)
                return _sources(found)

            try:
                from app.extractors.voe import VoeExtractor, find_sources, looks_like_voe
            except ImportError:
                VoeExtractor = None  # type: ignore
                find_sources = None  # type: ignore
                looks_like_voe = None  # type: ignore

            if VoeExtractor is not None and (
                "/e/" in iframe or "brittanytotalunder.com" in iframe or looks_like_voe(player_html)
            ):
                try:
                    voe = VoeExtractor(timeout=self.timeout, http=self.http)
                    voe_sources = await voe.extract(iframe, referer=url)
                    if voe_sources:
                        logger.info("voe resolvió %s", iframe)
                        return voe_sources
                except ExtractorError as exc:
                    logger.debug("voe no resolvió %s: %s", iframe, exc)

            if looks_like_voe and looks_like_voe(player_html):
                sources = find_sources(player_html)  # type: ignore
                if sources:
                    logger.info("voe (por contenido) resolvió %s", iframe)
                    return sources

        raise ExtractorError(
            "Ningún reproductor del bridge dio una URL de vídeo "
            f"(probados: {', '.join(played)})"
        )