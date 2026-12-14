"""Proxy de vídeo firmado: Seanime nunca habla con hosts que exigen sesión.

Los enlaces los genera AniREST (`sign`) y solo se sirven si la firma HMAC y la
caducidad son válidas, así que no es un proxy abierto. Usa la misma `HttpSession`
que los extractores (cookies compartidas), reenvía `Range` para poder buscar en
MP4 y reescribe las playlists HLS para que sus hijos pasen también por aquí.
Los segmentos no se guardan en caché: son decenas de MB y la API no depende de
Redis; el reproductor ya los pide una sola vez.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
from collections.abc import AsyncIterator
from urllib.parse import urljoin, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from app.config import AppSettings
from app.schemas import EpisodeServer, VideoSource
from app.transport.http_session import HttpSession

router = APIRouter()

PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
FORWARD_REQUEST = ("range", "if-range")
FORWARD_RESPONSE = (
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "etag",
    "last-modified",
)
URI_ATTR_RE = re.compile(r'URI="([^"]+)"')
MAX_PLAYLIST_BYTES = 5 * 1024 * 1024


def _b64(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def _unb64(value: str) -> str:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()


def _signature(secret: str, url: str, referer: str, expires: int) -> str:
    message = f"{url}\n{referer}\n{expires}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def sign(settings: AppSettings, url: str, referer: str = "") -> str:
    """URL pública del proxy para `url`, firmada y con caducidad."""
    expires = int(time.time()) + settings.proxy_link_ttl
    signature = _signature(settings.proxy_secret, url, referer, expires)
    base = settings.proxy_base_url.rstrip("/")
    return (
        f"{base}/stream/proxy?u={_b64(url)}&r={_b64(referer)}&e={expires}&s={signature}"
    )


def proxy_enabled(settings: AppSettings) -> bool:
    """El proxy exige URL pública y secreto; sin ellos queda apagado."""
    return bool(settings.proxy_base_url and settings.proxy_secret)


def should_proxy(settings: AppSettings, url: str) -> bool:
    """¿El host de la fuente está en `proxy_hosts` (o es `*`)?"""
    if not proxy_enabled(settings):
        return False
    hosts = [h.strip().lower() for h in settings.proxy_hosts.split(",") if h.strip()]
    host = (urlsplit(url).hostname or "").lower()
    return any(
        entry == "*" or host == entry or host.endswith(f".{entry}") for entry in hosts
    )


def proxy_server(settings: AppSettings, server: EpisodeServer) -> EpisodeServer:
    """Sustituye la `url` de las fuentes marcadas por su enlace del proxy."""
    referer = settings.proxy_referer or next(
        (v for k, v in server.headers.items() if k.lower() == "referer"), ""
    )
    sources = [
        source.model_copy(update={"url": sign(settings, source.url, referer)})
        if should_proxy(settings, source.url)
        else source
        for source in server.video_sources
    ]
    return server.model_copy(update={"video_sources": sources})


def proxy_urls(settings: AppSettings, sources: list[VideoSource]) -> dict[str, str]:
    """Mapa `url original → url del proxy` (para el endpoint de depuración)."""
    if not proxy_enabled(settings):
        return {}
    return {
        s.url: sign(settings, s.url) for s in sources if should_proxy(settings, s.url)
    }


def rewrite_playlist(
    text: str, base_url: str, settings: AppSettings, referer: str
) -> str:
    """Hace que cada playlist hija, segmento y clave del HLS pase por el proxy."""

    def wrap(target: str) -> str:
        absolute = urljoin(base_url, target)
        return sign(settings, absolute, referer)

    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append(line)
        elif stripped.startswith("#"):
            lines.append(URI_ATTR_RE.sub(lambda m: f'URI="{wrap(m.group(1))}"', line))
        else:
            lines.append(wrap(stripped))
    return "\n".join(lines) + "\n"


def _is_playlist(url: str, content_type: str, head: bytes) -> bool:
    path = urlsplit(url).path.lower()
    return (
        path.endswith(".m3u8")
        or "mpegurl" in content_type.lower()
        or head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"#EXTM3U")
    )


@router.head("/stream/proxy", include_in_schema=False)
@router.get("/stream/proxy")
async def stream_proxy(
    request: Request, u: str, e: int, s: str, r: str = ""
) -> Response:
    """Sirve una URL firmada por AniREST (vídeo, playlist o segmento)."""
    settings: AppSettings = request.app.state.settings
    if not proxy_enabled(settings):
        raise HTTPException(404, "Proxy desactivado")
    try:
        url, referer = _unb64(u), _unb64(r) if r else ""
    except ValueError as exc:
        raise HTTPException(400, "Parámetros mal codificados") from exc
    expected = _signature(settings.proxy_secret, url, referer, e)
    if not hmac.compare_digest(expected, s) or e < time.time():
        raise HTTPException(403, "Firma inválida o caducada")
    if urlsplit(url).scheme not in {"http", "https"}:
        raise HTTPException(400, "Solo http/https")

    if request.method == "HEAD":
        kind = PLAYLIST_TYPE if _looks_like_playlist(url, "") else "video/mp4"
        return Response(status_code=200, media_type=kind)

    http: HttpSession = request.app.state.http
    headers = {
        key.title(): value
        for key, value in request.headers.items()
        if key.lower() in FORWARD_REQUEST
    }
    if referer:
        headers["Referer"] = referer
    upstream = await http.open_stream(url, headers=headers)

    content_type = upstream.headers.get("content-type", "")
    if upstream.status < 400 and _looks_like_playlist(url, content_type):
        try:
            body = await _read_limited(upstream.chunks)
        finally:
            await upstream.close()
        if _is_playlist(url, content_type, body[:16]):
            text = rewrite_playlist(
                body.decode("utf-8", errors="replace"), url, settings, referer
            )
            return Response(text, media_type=PLAYLIST_TYPE)
        return Response(body, status_code=upstream.status, media_type=content_type)

    async def body_iter() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.chunks:
                yield chunk
        finally:
            await upstream.close()

    out = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() in FORWARD_RESPONSE
    }
    return StreamingResponse(body_iter(), status_code=upstream.status, headers=out)


def _looks_like_playlist(url: str, content_type: str) -> bool:
    return (
        urlsplit(url).path.lower().endswith(".m3u8")
        or "mpegurl" in content_type.lower()
    )


async def _read_limited(chunks: AsyncIterator[bytes]) -> bytes:
    data = bytearray()
    async for chunk in chunks:
        data.extend(chunk)
        if len(data) > MAX_PLAYLIST_BYTES:
            raise HTTPException(502, "Playlist demasiado grande")
    return bytes(data)
