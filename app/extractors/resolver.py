"""Elige el extractor de una URL y sustituye embeds por fuentes reales."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence

from app.errors import ExtractorError
from app.extractors.base import BaseExtractor
from app.schemas import EpisodeServer, VideoSource

SLACK = 5.0

logger = logging.getLogger(__name__)


class StreamResolver:
    """Resuelve URLs con el extractor más específico disponible."""

    def __init__(self, extractors: Sequence[BaseExtractor]) -> None:
        self.extractors = list(extractors)

    def find(self, url: str) -> BaseExtractor | None:
        """Primero un extractor concreto; el comodín queda como último recurso."""
        for extractor in self.extractors:
            if not extractor.is_wildcard and extractor.matches(url):
                return extractor
        for extractor in self.extractors:
            if extractor.is_wildcard and extractor.matches(url):
                return extractor
        return None

    async def resolve(
        self, url: str, referer: str | None = None
    ) -> list[VideoSource]:
        """Fuentes reales de una URL; lanza `ExtractorError` si no hay ninguna."""
        extractor = self.find(url)
        if extractor is None:
            raise ExtractorError(f"No hay extractor para {url}")
        try:
            sources = await asyncio.wait_for(
                extractor.extract(url, referer), extractor.timeout + SLACK
            )
        except TimeoutError as exc:
            raise ExtractorError(
                f"El extractor '{extractor.name}' tardó demasiado con {url}"
            ) from exc
        if not sources:
            raise ExtractorError(
                f"El extractor '{extractor.name}' no encontró vídeo en {url}"
            )
        return sources

    async def resolve_server(self, server: EpisodeServer) -> EpisodeServer:
        """Cambia las fuentes sin resolver (`type: unknown`) por las extraídas.

        Las que fallen se quedan tal cual: el proveedor sigue mandando.
        """
        referer = _referer(server.headers)
        pending = [
            source for source in server.video_sources if source.type == "unknown"
        ]
        if not pending:
            return server

        results = await asyncio.gather(
            *(self._try(source.url, referer) for source in pending)
        )
        resolved = {
            source.url: sources
            for source, sources in zip(pending, results, strict=True)
            if sources
        }
        if not resolved:
            return server

        video_sources: list[VideoSource] = []
        seen: set[str] = set()
        for source in server.video_sources:
            replacement = resolved.get(source.url)
            for candidate in replacement or [source]:
                if candidate.url in seen:
                    continue
                seen.add(candidate.url)
                video_sources.append(candidate)
        return server.model_copy(update={"video_sources": video_sources})

    async def _try(self, url: str, referer: str | None) -> list[VideoSource]:
        try:
            return await self.resolve(url, referer)
        except Exception as error:  # el proveedor manda; un extractor roto no rompe
            logger.warning("Sin resolver %s: %s", url, error)
            return []


def _referer(headers: dict[str, str]) -> str | None:
    for key, value in headers.items():
        if key.lower() == "referer":
            return value
    return None
