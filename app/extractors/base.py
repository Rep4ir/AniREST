"""Interfaz de extractores de vídeo y auto-registro por host."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import urlparse

from app.schemas import VideoSource

if TYPE_CHECKING:
    from app.transport.http_session import HttpSession

WILDCARD = "*"

EXTRACTORS: list[type[BaseExtractor]] = []


def register(extractor_cls: type[BaseExtractor]) -> type[BaseExtractor]:
    """Añade un extractor al registro; el orden decide quién gana a igualdad."""
    if extractor_cls not in EXTRACTORS:
        EXTRACTORS.append(extractor_cls)
    return extractor_cls


class BaseExtractor(ABC):
    """Convierte la página de un reproductor en fuentes de vídeo.

    Las subclases declaran `hosts` (dominios que manejan, o `("*",)` para un
    comodín). El comodín solo se usa si ningún extractor concreto reconoce la URL.
    """

    name: ClassVar[str]
    hosts: ClassVar[tuple[str, ...]] = ()
    default_timeout: ClassVar[float] = 20.0

    def __init__(
        self,
        timeout: float | None = None,
        http: HttpSession | None = None,
    ) -> None:
        self.timeout = self.default_timeout if timeout is None else timeout
        self.http = http

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if getattr(cls, "name", ""):
            register(cls)

    @property
    def is_wildcard(self) -> bool:
        """El extractor acepta cualquier URL (fallback)."""
        return WILDCARD in self.hosts

    def matches(self, url: str) -> bool:
        """¿Este extractor sabe resolver la URL?"""
        host = (urlparse(url).hostname or "").lower()
        if not host:
            return False
        for pattern in self.hosts:
            if pattern == WILDCARD:
                return True
            pattern = pattern.lower()
            if host == pattern or host.endswith(f".{pattern}"):
                return True
        return False

    @abstractmethod
    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        """Devuelve las fuentes del reproductor; lista vacía si no hay ninguna."""
