"""Detección de retos anti-bot en una respuesta HTTP."""

import logging

from __future__ import annotations

from collections.abc import Mapping

logger = logging.getLogger(__name__)

CHALLENGE_STATUSES = frozenset({403, 429, 503})

# Marcadores que delatan una página de reto en lugar de contenido real.
# Se comparan en minúsculas.
CHALLENGE_MARKERS = (
    # Cloudflare clásico (IUAM / JS challenge)
    "challenge-platform",
    "cf-chl-",
    "_cf_chl_opt",
    "cf_chl_opt",
    "cf_chl_prog",
    "cf-browser-verification",
    "cf-error-details",
    "cf-challenge",
    # Cloudflare JS Detections (jsd) — visto en website.animelatinohd.com
    "__cf$cv$params",
    "/cdn-cgi/challenge-platform/",
    "jsd/main.js",
    # Cloudflare Managed Challenge / Turnstile
    "cf-turnstile",
    "challenges.cloudflare.com",
    "turnstile",
    # Frases típicas de reto
    "just a moment",
    "checking your browser",
    "verifying you are human",
    "verificando tu navegador",
    "please wait while we verify",
    "attention required!",
    "access denied",
    # Challenge genérico
    "orchestrate/chl_page",
    "captcha-delivery.com",
    "datadome",
    "perimeterx",
    "px-captcha",
)

_HEADER_MARKERS = frozenset({"challenge", "managed_challenge", "js_challenge"})

_BODY_MARKERS: tuple[bytes, ...] = (
    b"just a moment...",
    b"attention required! | cloudflare",
    b"checking your browser before accessing",
    b"enable javascript and cookies to continue",
    b"_cf_chl_opt",
    b"cf-chl-",
    b"challenge-platform",
    b"/cdn-cgi/challenge-platform",
)

_SCAN_LIMIT = 20_000


def _header(headers: Mapping[str, str], name: str) -> str:
    for key, value in headers.items():
        if key.lower() == name:
            return value.lower()
    return ""


def is_challenge(html: str | None) -> bool:
    """Devuelve True si el HTML parece una página de reto anti-bot."""
    if not html:
        return False
    lowered = html.lower()
    for marker in CHALLENGE_MARKERS:
        if marker in lowered:
            logger.debug("is_challenge: marcador detectado %r", marker)
            return True
    return False
