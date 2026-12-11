"""Descubrimiento de extractores.

Un host nuevo es un archivo más en este paquete: se importa y se registra solo.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import TYPE_CHECKING

from app.extractors.base import EXTRACTORS, BaseExtractor
from app.extractors.resolver import StreamResolver

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

_SKIP = {"base", "resolver"}


def discover() -> None:
    """Importa todos los módulos de extractores para que se auto-registren."""
    for module in pkgutil.iter_modules(__path__):
        if module.name in _SKIP or module.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{module.name}")


def build_resolver(
    timeout: float | None = None, http: HttpSession | None = None
) -> StreamResolver:
    """Instancia cada extractor registrado, con timeout y sesión HTTP compartidos."""
    discover()
    return StreamResolver([cls(timeout=timeout, http=http) for cls in EXTRACTORS])


__all__ = [
    "EXTRACTORS",
    "BaseExtractor",
    "StreamResolver",
    "build_resolver",
    "discover",
]
