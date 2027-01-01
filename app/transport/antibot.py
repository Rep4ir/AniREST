"""Detección de páginas de reto anti-bot (Cloudflare, etc.)."""

from __future__ import annotations

import logging
from collections.abc import Mapping

logger = logging.getLogger(__name__)

# Solo marcadores que aparecen en una página de reto real.
# No incluir __CF$cv$params, jsd/main.js ni /cdn-cgi/challenge-platform/:
# están también en páginas normales de Cloudflare.
STRONG_MARKERS = (
    "cf-chl-",
    "_cf_chl_opt",
    "cf_chl_opt",
    "cf_chl_prog",
    "cf-browser-verification",
    "cf-challenge",
    "just a moment",
    "checking your browser",
    "verifying you are human",
    "verificando tu navegador",
    "orchestrate/chl_page",
    "captcha-delivery.com",
)


def is_challenge(
    status: int,
    headers: Mapping[str, str] | None,
    content: bytes | str | None,
) -> bool:
    """True si la respuesta es una página de reto anti-bot."""
    if content is None:
        return False

    if isinstance(content, bytes):
        text = content.decode("utf-8", errors="ignore")
    else:
        text = content

    lowered = text.lower()

    if status in (403, 503) and any(m in lowered for m in STRONG_MARKERS):
        return True

    if "<title>just a moment" in lowered or "just a moment..." in lowered:
        return True

    if "_cf_chl_opt" in lowered or "cf-chl-" in lowered:
        return True

    return False