"""Descarta fuentes de vídeo que no responden.

Los CDN de los sitios sirven a veces espejos caídos: la fuente existe en el
payload pero su playlist devuelve un error. El reproductor elige una y se queda
sin vídeo, así que se comprueban antes de devolverlas.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from app.schemas import VideoSource

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

RANGE_BYTES = "bytes=0-2047"
PLAYLIST_PREFIX = "#EXTM3U"

logger = logging.getLogger(__name__)


def _is_http(url: str) -> bool:
    return url.lower().startswith(("http://", "https://"))


def _is_playlist(source: VideoSource) -> bool:
    return source.type == "m3u8"


async def _probe(
    source: VideoSource,
    http: HttpSession,
    headers: Mapping[str, str],
    budget: float,
) -> bool:
    """`True` si la fuente parece servible; cualquier fallo la descarta."""

    async def check() -> bool:
        if _is_playlist(source):
            response = await http.get(
                source.url, headers={**headers, "Range": RANGE_BYTES}
            )
            if not response.ok:
                return False
            return response.text.lstrip("\ufeff \t\r\n").startswith(PLAYLIST_PREFIX)
        response = await http.request("HEAD", source.url, headers=headers)
        return response.status < 400

    try:
        async with asyncio.timeout(budget):
            return await check()
    except Exception as error:  # una fuente rota no debe romper la respuesta
        logger.warning("Fuente descartada %s: %s", source.url, error)
        return False


async def drop_dead_sources(
    sources: Sequence[VideoSource],
    http: HttpSession | None,
    *,
    headers: Mapping[str, str] | None = None,
    budget: float = 4.0,
) -> list[VideoSource]:
    """Devuelve las fuentes que responden, en su orden original.

    Sin sesión HTTP, sin tiempo de comprobación o con una sola fuente no se
    comprueba nada. Si no sobrevive ninguna se devuelven todas: es mejor que el
    reproductor lo intente a quedarse sin lista.
    """
    original = list(sources)
    if http is None or budget <= 0 or len(original) < 2:
        return original

    shared = dict(headers or {})
    results = await asyncio.gather(
        *(
            _probe(source, http, shared, budget) if _is_http(source.url) else _keep()
            for source in original
        )
    )
    alive = [source for source, ok in zip(original, results, strict=True) if ok]
    return alive or original


async def _keep() -> bool:
    """Las URLs que no son HTTP no se pueden comprobar: se conservan."""
    return True
