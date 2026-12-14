"""Extractor de VOE: descifra el JSON ofuscado de la página del reproductor.

`yt-dlp` no trae extractor de VOE (se comprobó en la versión instalada), así que
delegarle la URL solo llegaría al extractor genérico. La página `/e/<id>` redirige
por JavaScript a un dominio rotativo y publica un
`<script type="application/json">["..."]</script>` cuyo texto se ofusca así:
JSON → base64 → inversión → desplazamiento +3 → base64 → separadores → ROT13.
Aquí se deshace sin ejecutar JavaScript.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import json
import logging
import re
from typing import Any
from urllib.parse import urljoin

from app.errors import ExtractorError
from app.extractors.animelatinohd import is_demo
from app.extractors.base import BaseExtractor
from app.schemas import VideoSource

VOE_HOSTS = (
    "voe.sx",
    "allisonargueworker.com",
    "audaciousdefaulthouse.com",
    "charlestough.com",
)
VOE_MARKERS = ("@$", "^^", "~@", "%?", "*~", "!!", "#&")
MAX_REDIRECTS = 3

JSON_RE = re.compile(
    r"""<script[^>]+type=["']application/json["'][^>]*>(.*?)</script>""", re.S | re.I
)
REDIRECT_RE = re.compile(r"""window\.location\.href\s*=\s*["']([^"']+)["']""")

logger = logging.getLogger(__name__)


def decode_payload(payload: str) -> dict[str, Any]:
    """Deshace la ofuscación de VOE; lanza `ValueError` si el formato cambió."""
    text = codecs.decode(payload, "rot13")
    for marker in VOE_MARKERS:
        text = text.replace(marker, "")
    try:
        shifted = base64.b64decode(text + "=" * (-len(text) % 4)).decode("latin-1")
        unshifted = "".join(chr(ord(char) - 3) for char in shifted)[::-1]
        raw = base64.b64decode(unshifted + "=" * (-len(unshifted) % 4))
        data = json.loads(raw)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Carga de VOE ilegible: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("La carga de VOE no es un objeto")
    return data


def find_sources(html: str) -> list[VideoSource]:
    """Fuentes (HLS primero, luego MP4) del HTML de VOE; vacío si no hay."""
    for block in JSON_RE.findall(html):
        try:
            items = json.loads(block)
            payload = items[0] if isinstance(items, list) else items
            data = decode_payload(str(payload))
        except (ValueError, IndexError, TypeError):
            continue
        urls = [
            ("m3u8", data.get("source")),
            ("mp4", data.get("direct_access_url")),
        ]
        return [
            VideoSource(url=url, type=kind, quality="auto")  # type: ignore[arg-type]
            for kind, url in urls
            if isinstance(url, str) and url.startswith("http") and not is_demo(url)
        ]
    return []


def looks_like_voe(html: str) -> bool:
    """El HTML parece de VOE aunque el dominio sea desconocido (rotan a menudo)."""
    return bool(find_sources(html)) or (
        "window.location.href" in html and "/e/" in html and len(html) < 4000
    )


class VoeExtractor(BaseExtractor):
    """Reproductor VOE y sus dominios espejo."""

    name = "voe"
    hosts = VOE_HOSTS

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Sigue las redirecciones JS del embed y descifra la fuente."""
        if self.http is None:
            raise ExtractorError("El extractor 'voe' necesita una HttpSession")
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            response = await self.http.get(
                current, headers={"Referer": referer} if referer else None
            )
            if not response.ok:
                raise ExtractorError(f"VOE respondió {response.status}")
            sources = find_sources(response.text)
            if sources:
                logger.debug("voe: %s resuelto con %d fuentes", current, len(sources))
                return sources
            redirect = REDIRECT_RE.search(response.text)
            if redirect is None:
                break
            current = urljoin(current, redirect.group(1))
        raise ExtractorError("VOE no trae ninguna fuente (¿enlace caído o rediseño?)")
