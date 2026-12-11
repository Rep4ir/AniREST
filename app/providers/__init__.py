"""Descubrimiento y construcción de proveedores.

Un sitio nuevo es un archivo más en este paquete: se importa y se registra solo.
"""

from __future__ import annotations

import importlib
import pkgutil

from app.providers.base import BaseProvider
from app.providers.registry import (
    PROVIDERS,
    get_provider_class,
    provider_names,
    register,
)
from app.transport.http_session import HttpSession

_SKIP = {"base", "registry"}


def discover() -> None:
    """Importa todos los módulos de proveedores para que se auto-registren."""
    for module in pkgutil.iter_modules(__path__):
        if module.name in _SKIP or module.name.startswith("_"):
            continue
        importlib.import_module(f"{__name__}.{module.name}")


def build_providers(http: HttpSession) -> dict[str, BaseProvider]:
    """Instancia cada proveedor registrado con la sesión HTTP compartida."""
    discover()
    return {name: cls(http) for name, cls in PROVIDERS.items()}


__all__ = [
    "PROVIDERS",
    "BaseProvider",
    "build_providers",
    "discover",
    "get_provider_class",
    "provider_names",
    "register",
]
