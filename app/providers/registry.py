"""Registro de proveedores: cada subclase de `BaseProvider` se registra sola."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.errors import ProviderNotFound

if TYPE_CHECKING:
    from app.providers.base import BaseProvider

PROVIDERS: dict[str, type[BaseProvider]] = {}


def register(provider_cls: type[BaseProvider]) -> type[BaseProvider]:
    """Registra un proveedor por su `name`; falla si se repite."""
    name = provider_cls.name
    existing = PROVIDERS.get(name)
    if existing is not None and existing is not provider_cls:
        raise ValueError(f"Proveedor duplicado: {name!r}")
    PROVIDERS[name] = provider_cls
    return provider_cls


def provider_names() -> list[str]:
    """Nombres registrados, en orden alfabético."""
    return sorted(PROVIDERS)


def get_provider_class(name: str) -> type[BaseProvider]:
    """Devuelve la clase registrada o lanza `ProviderNotFound`."""
    try:
        return PROVIDERS[name]
    except KeyError as exc:
        raise ProviderNotFound(f"Proveedor desconocido: {name}", provider=name) from exc
