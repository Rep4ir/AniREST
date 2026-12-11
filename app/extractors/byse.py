"""Cadena de Byse: `/e/<code>` → API de embed → playback cifrado.

Byse (`byseraguci.com`) es el reproductor SPA con el que animelatinohd sirve
algunos servidores: la página no lleva el vídeo, hay que pedir las fuentes a su
API y descifrarlas. El navegador hace cinco pasos y este extractor los repite:

1. `GET /embed/details` en el sitio: devuelve `embed_frame_url`.
2. `GET /embed/settings` en el host del reproductor: dice si hay captcha.
3. `POST /embed/captcha`: reto proof-of-work que resuelve `byse_pow.js` con Node.
4. `POST /embed/captcha/verify`: cambia la solución por un token.
5. `POST /embed/playback`: devuelve el payload AES-256-GCM con el `.m3u8`.

Capturas reales del 2026-12-11 en `tests/fixtures/byse/`.
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import get_settings
from app.errors import ExtractorError
from app.extractors.base import BaseExtractor
from app.schemas import VideoSource, VideoSourceType

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

BYSE_HOST = "byseraguci.com"
POW_BUDGET_MS = 18_000
POW_SCRIPT = Path(__file__).with_name("byse_pow.js")
POW_START_MARGIN = 10.0
KEY_PARTS = 30


def _require_http(extractor: BaseExtractor) -> HttpSession:
    if extractor.http is None:
        raise ExtractorError(
            f"El extractor '{extractor.name}' necesita una HttpSession"
        )
    return extractor.http


async def solve_pow(
    nonce: str, difficulty: int, budget_ms: int = POW_BUDGET_MS
) -> str:
    """Resuelve el reto con Node, en un subproceso.

    Con 16 bits tarda 2-6 s de media; el presupuesto deja sitio al
    `ANIREST_EXTRACTOR_TIMEOUT` (20 s) y al margen del resolver.
    """
    request = json.dumps(
        {"nonce": nonce, "difficulty": difficulty, "budgetMs": budget_ms}
    )
    try:
        process = await asyncio.create_subprocess_exec(
            get_settings().node_binary,
            str(POW_SCRIPT),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (FileNotFoundError, PermissionError) as error:
        raise ExtractorError(
            "Falta 'node' (o ANIREST_NODE_BINARY) para resolver el reto de Byse"
        ) from error

    timeout = budget_ms / 1000 + POW_START_MARGIN
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(request.encode()), timeout=timeout
        )
    except TimeoutError as error:
        process.kill()
        await process.wait()
        raise ExtractorError("El reto de Byse no terminó a tiempo") from error

    solution = stdout.decode().strip()
    if process.returncode == 2 or not solution:
        raise ExtractorError(
            f"El reto de Byse ({difficulty} bits) agotó {budget_ms / 1000:.0f}s"
        )
    if process.returncode != 0:
        detail = stderr.decode(errors="replace").strip()
        raise ExtractorError(f"Node no pudo resolver el reto de Byse: {detail}")
    return solution


def _b64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _key(payload: Mapping[str, Any]) -> bytes:
    """Clave AES: dos trozos de `key_parts`, elegidos por `version`."""
    parts = payload.get("key_parts") or []
    version = int(payload.get("version") or 1)
    mirror = 31 - version
    if not 1 <= version <= 20 or mirror > len(parts):
        raise ExtractorError(f"Versión de cifrado de Byse desconocida: {version}")
    return _b64url(str(parts[version - 1])) + _b64url(str(parts[mirror - 1]))


def decrypt_playback(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Descifra el payload AES-256-GCM y devuelve su JSON."""
    if payload.get("algorithm") != "AES-256-GCM":
        algorithm = payload.get("algorithm")
        raise ExtractorError(f"Cifrado de Byse no soportado: {algorithm}")
    key = _key(payload)
    if len(key) != 32:
        raise ExtractorError("Clave AES de Byse con longitud inesperada")
    try:
        iv = _b64url(str(payload["iv"]))
        data = _b64url(str(payload["payload"]))
        clear = AESGCM(key).decrypt(iv, data, None)
    except (KeyError, InvalidTag) as error:
        raise ExtractorError(f"Payload de Byse ilegible: {error}") from error
    return json.loads(clear)


def _source_type(url: str, mime: str) -> VideoSourceType:
    if "mpegurl" in mime or ".m3u8" in url:
        return "m3u8"
    if "mp4" in mime or ".mp4" in url:
        return "mp4"
    return "unknown"


def playback_sources(data: Mapping[str, Any]) -> list[VideoSource]:
    """Fuentes del playback descifrado, sin repetir URLs."""
    sources: list[VideoSource] = []
    seen: set[str] = set()
    for item in data.get("sources") or []:
        url = str(item.get("url") or "")
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        label = item.get("label")
        sources.append(
            VideoSource(
                url=url,
                type=_source_type(url, str(item.get("mime_type") or "")),
                quality=str(label or "auto"),
                label=str(label) if label else None,
            )
        )
    if not sources:
        raise ExtractorError("El playback de Byse no trae ninguna fuente")
    return sources


def _embed_headers(page: str, referer: str | None) -> dict[str, str]:
    """Cabeceras que el reproductor manda para autorizar el embed."""
    embedder = urlparse(referer or page)
    return {
        "X-Embed-Origin": embedder.netloc,
        "X-Embed-Referer": referer or page,
        "X-Embed-Parent": page,
    }


async def _json(
    http: HttpSession,
    method: str,
    url: str,
    headers: Mapping[str, str] | None = None,
    body: Any | None = None,
) -> Any:
    response = await http.request(method, url, headers=headers, json_body=body)
    if not response.ok:
        raise ExtractorError(f"Byse respondió {response.status} en {url}")
    try:
        return response.json()
    except ValueError as error:
        raise ExtractorError(f"Byse no devolvió JSON en {url}") from error


class ByseExtractor(BaseExtractor):
    """Reproductor Byse: detalles, reto resuelto y playback descifrado."""

    name = "byse"
    hosts = (BYSE_HOST,)
    default_timeout = 35.0

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Recorre la API de Byse hasta el `.m3u8` del playback."""
        http = _require_http(self)
        page = url.split("#", 1)[0].rstrip("/")
        code = page.rsplit("/", 1)[-1]
        if not code:
            raise ExtractorError(f"URL de Byse sin código: {url}")

        details = await _json(
            http, "GET", f"https://{BYSE_HOST}/api/videos/{code}/embed/details"
        )
        frame = str(details.get("embed_frame_url") or "")
        if not frame.startswith("http"):
            raise ExtractorError("El embed de Byse no trae 'embed_frame_url'")

        api = f"https://{urlparse(frame).netloc}/api/videos/{code}/embed"
        headers = _embed_headers(page, referer)
        settings = await _json(http, "GET", f"{api}/settings", headers)
        captcha = await self._captcha(http, api, headers, settings)

        extra: dict[str, str] = {}
        if captcha:
            extra["X-Captcha-Token"] = captcha
        extra["Origin"] = "https://" + urlparse(frame).netloc
        extra["Referer"] = frame
        playback = await _json(
            http,
            "POST",
            f"{api}/playback",
            {**headers, **extra, "Content-Type": "application/json"},
            {"fingerprint": {}},
        )
        payload = playback.get("playback")
        if not isinstance(payload, Mapping):
            raise ExtractorError("El playback de Byse no trae payload cifrado")
        return playback_sources(decrypt_playback(payload))

    async def _captcha(
        self,
        http: HttpSession,
        api: str,
        headers: Mapping[str, str],
        settings: Mapping[str, Any],
    ) -> str | None:
        """Token del reto, o `None` si el vídeo no lo pide."""
        if not settings.get("captcha_required"):
            return None
        challenge = await _json(
            http,
            "POST",
            f"{api}/captcha",
            {**headers, "Content-Type": "application/json"},
            {},
        )
        nonce = str(challenge.get("pow_nonce") or "")
        token = str(challenge.get("pow_token") or "")
        difficulty = int(challenge.get("pow_difficulty") or 0)
        if not nonce or not token or difficulty <= 0:
            raise ExtractorError("Reto de Byse incompleto")
        solution = await solve_pow(nonce, difficulty)
        verified = await _json(
            http,
            "POST",
            f"{api}/captcha/verify",
            {**headers, "Content-Type": "application/json"},
            {"pow_token": token, "solution": solution},
        )
        result = str(verified.get("token") or "")
        if not result:
            raise ExtractorError("Byse no devolvió token tras el reto")
        return result
