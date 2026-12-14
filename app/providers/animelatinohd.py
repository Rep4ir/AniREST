"""Proveedor de AnimeLatinoHD (sitio Next.js detrás de Cloudflare).

El sitio usa el App Router de Next.js: cada página envía los datos como *flight
stream* en `self.__next_f.push([1, "<json>"])`. Ahí está `data`, con los
resultados del directorio, los episodios o la lista de reproductores.

Capturas reales del 2026-12-10 en `tests/fixtures/animelatinohd/`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.errors import ProviderError
from app.providers.base import BaseProvider
from app.schemas import (
    EpisodeDetails,
    EpisodeServer,
    SearchOptions,
    SearchResult,
    Settings,
    VideoSource,
)
from app.transport.http_session import HttpResponse

BASE_URL = "https://www.animelatinohd.com"
HEADERS = {
    "Referer": f"{BASE_URL}/",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

DEFAULT_SERVER = "default"

_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.S)


def _flight(html: str) -> str:
    """Concatena el flight stream de Next.js que va en la página."""
    chunks: list[str] = []
    for match in _PUSH_RE.finditer(html):
        try:
            chunks.append(json.loads(match.group(1)))
        except json.JSONDecodeError:
            continue
    if not chunks:
        raise ProviderError(
            "La página no trae el stream de Next.js (¿reto o rediseño?)"
        )
    return "".join(chunks)


def _payload(html: str) -> Any:
    """Devuelve el valor de `data` del flight stream (lista o diccionario)."""
    stream = _flight(html)
    start = 0
    while True:
        index = stream.find('"data":', start)
        if index < 0:
            raise ProviderError("El stream de Next.js no contiene 'data'")
        try:
            value, _ = json.JSONDecoder().raw_decode(stream, index + len('"data":'))
        except json.JSONDecodeError:
            start = index + 1
            continue
        if isinstance(value, (list, dict)):
            return value
        start = index + 1


def _entries(value: Any) -> list[dict[str, Any]]:
    """Lista de diccionarios, aceptando también diccionarios indexados."""
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _record(value: Any) -> dict[str, Any]:
    """Primer diccionario de un valor que puede venir suelto o en lista."""
    entries = _entries(value)
    return entries[0] if entries else {}


def _text(item: dict[str, Any], *keys: str) -> str:
    """Primer valor textual no vacío entre varias claves candidatas."""
    for key in keys:
        value = item.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _number(value: Any) -> float | None:
    """Número de episodio como float, tolerando cadenas."""
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


_ALIASES = {
    "SUB": {"sub", "subtitulado", "japones", "japonés"},
    "LAT": {"lat", "latino", "dub", "doblaje"},
    "CAST": {"cast", "esp", "castellano", "españa", "espana", "spain", "es-es"},
}


def _canonical(value: str) -> str | None:
    """Idioma canónico (`SUB`/`LAT`/`CAST`) de un alias, o `None` si no se conoce."""
    lowered = value.strip().lower()
    for language, aliases in _ALIASES.items():
        if lowered in aliases:
            return language
    return None


def _language(player: dict[str, Any]) -> str:
    """Idioma del reproductor, canónico si se reconoce (`SUB` / `LAT` / `CAST`)."""
    raw = _text(player, "language", "languaje")
    return _canonical(raw) or raw.upper()


def _is_visible(player: dict[str, Any]) -> bool:
    """El sitio marca reproductores que solo se muestran en móvil."""
    return bool(player.get("show_desktop", True) or player.get("show_mobile", True))


def _normalize_server(server: str) -> str | None:
    """Traduce el servidor pedido a idioma; `default` los devuelve todos."""
    value = server.strip().lower()
    if value in {"", DEFAULT_SERVER}:
        return None
    language = _canonical(value)
    if language is None:
        raise ProviderError(f"Servidor desconocido: {server}")
    return language


class AnimeLatinoHDProvider(BaseProvider):
    """Búsqueda, episodios y reproductores de animelatinohd.com."""

    name = "animelatinohd"

    def get_settings(self) -> Settings:
        """El sitio separa las fuentes por idioma (`SUB`, `LAT` y `CAST`)."""
        return Settings(
            episode_servers=["SUB", "LAT", "CAST"],
            supports_dub=True,
        )

    async def search(self, options: SearchOptions) -> list[SearchResult]:
        """Busca en el directorio; si no hay consulta usa el título de AniList."""
        query = options.query.strip() or _media_title(options)
        if not query:
            return []
        response = await self.http.get(
            f"{BASE_URL}/directorio", params={"search": query}, headers=HEADERS
        )
        _ensure_ok(response, "la búsqueda")
        payload = _payload(response.text)
        results: list[SearchResult] = []
        for item in _entries(payload):
            slug = _text(item, "slug")
            title = _text(item, "name", "title")
            if not slug or not title:
                continue
            results.append(
                SearchResult(
                    id=slug,
                    title=title,
                    url=f"{BASE_URL}/anime/{slug}",
                    sub_or_dub="both",
                )
            )
        return results

    async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
        """Lista los episodios del título, en orden ascendente."""
        slug = provider_media_id.strip().strip("/")
        if not slug:
            raise ProviderError("Falta el identificador del título")
        response = await self.http.get(f"{BASE_URL}/anime/{slug}", headers=HEADERS)
        _ensure_ok(response, "la ficha del título")
        payload = _payload(response.text)
        if not isinstance(payload, dict):
            raise ProviderError("La ficha del título no trae episodios")
        page_slug = _text(_record(payload.get("anime")), "slug") or slug
        episodes: list[EpisodeDetails] = []
        for item in _entries(payload.get("episodes")):
            number = _number(item.get("number"))
            if number is None:
                continue
            label = f"{number:g}"
            episodes.append(
                EpisodeDetails(
                    id=f"{page_slug}:{label}",
                    number=int(number),
                    url=f"{BASE_URL}/ver/{page_slug}/{label}",
                    title=f"Episodio {label}",
                )
            )
        episodes.sort(key=lambda episode: episode.number)
        return episodes

    async def find_episode_server(
        self, episode: EpisodeDetails, server: str
    ) -> EpisodeServer:
        """Devuelve los reproductores del episodio para el idioma pedido."""
        wanted = _normalize_server(server)
        response = await self.http.get(episode.url, headers=HEADERS)
        _ensure_ok(response, "el episodio")
        payload = _payload(response.text)
        if not isinstance(payload, dict):
            raise ProviderError("La página del episodio no trae reproductores")
        sources: list[VideoSource] = []
        for player in _entries(payload.get("players")):
            language = _language(player)
            if wanted is not None and language != wanted:
                continue
            if not _is_visible(player):
                continue
            url = _text(player, "bridge_url", "url")
            if not url:
                continue
            name = _text(player, "server_name", "server") or "servidor"
            sources.append(
                VideoSource(
                    url=url,
                    type="unknown",
                    quality=f"{language} {name}",
                    label=name,
                )
            )
        if not sources:
            raise ProviderError(
                f"El servidor '{server}' no tiene fuentes para este episodio",
                provider=self.name,
            )
        return EpisodeServer(
            server=wanted or DEFAULT_SERVER,
            headers={"Referer": f"{BASE_URL}/"},
            video_sources=sources,
        )


def _media_title(options: SearchOptions) -> str:
    """Título de reserva cuando la extensión no envía consulta."""
    media = options.media
    for candidate in (media.english_title, media.romaji_title):
        if candidate and candidate.strip():
            return candidate.strip()
    return ""


def _ensure_ok(response: HttpResponse, what: str) -> None:
    """Convierte una respuesta no 2xx en error de proveedor."""
    if not response.ok:
        raise ProviderError(f"El sitio falló al pedir {what} ({response.status})")
