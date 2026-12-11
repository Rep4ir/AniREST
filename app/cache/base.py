"""Interfaz de caché y helpers JSON."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any


class Cache(ABC):
    """Almacén clave-valor con TTL en segundos."""

    @abstractmethod
    async def get(self, key: str) -> bytes | None:
        """Devuelve el valor o `None` si no existe o caducó."""

    @abstractmethod
    async def set(self, key: str, value: bytes, ttl: int) -> None:
        """Guarda un valor durante `ttl` segundos."""

    @abstractmethod
    async def delete(self, key: str) -> None:
        """Elimina una clave si existe."""

    async def close(self) -> None:
        """Libera recursos; por defecto no hay nada que cerrar."""
        return None

    async def get_json(self, key: str) -> Any | None:
        """Lee y deserializa un valor JSON."""
        raw = await self.get(key)
        if raw is None:
            return None
        return json.loads(raw)

    async def set_json(self, key: str, value: Any, ttl: int) -> None:
        """Serializa un valor a JSON y lo guarda."""
        await self.set(key, json.dumps(value).encode("utf-8"), ttl)
