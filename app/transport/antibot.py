"""Detección de retos anti-bot en una respuesta HTTP."""

from __future__ import annotations

from collections.abc import Mapping

CHALLENGE_STATUSES = frozenset({403, 429, 503})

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


def is_challenge(status: int, headers: Mapping[str, str], body: bytes) -> bool:
    """Indica si la respuesta es una página de reto (Cloudflare y similares).

    El encabezado `cf-mitigated` es concluyente; si no está, se exige un código
    de bloqueo habitual y una firma reconocible en el cuerpo.
    """
    if _header(headers, "cf-mitigated") in _HEADER_MARKERS:
        return True
    if status not in CHALLENGE_STATUSES:
        return False
    head = body[:_SCAN_LIMIT].lower()
    return any(marker in head for marker in _BODY_MARKERS)
