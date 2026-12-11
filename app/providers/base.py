"""Interfaz común de proveedores y mecanismo de auto-registro."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from app.providers.registry import register
from app.schemas import (
    EpisodeDetails,
    EpisodeServer,
    SearchOptions,
    SearchResult,
    Settings,
)
from app.transport.http_session import HttpSession


class BaseProvider(ABC):
    """Proveedor de un sitio de anime.

    Las subclases declaran `name` (el que usa la URL) y solo pueden hablar con
    el sitio a través de `self.http`.
    """

    name: ClassVar[str]

    def __init__(self, http: HttpSession) -> None:
        self.http = http

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if getattr(cls, "name", ""):
            register(cls)

    @abstractmethod
    async def search(self, options: SearchOptions) -> list[SearchResult]:
        """Busca títulos y devuelve resultados del contrato de Seanime."""

    @abstractmethod
    async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
        """Lista los episodios de un título, ordenados por número."""

    @abstractmethod
    async def find_episode_server(
        self, episode: EpisodeDetails, server: str
    ) -> EpisodeServer:
        """Resuelve las fuentes de vídeo de un episodio."""

    @abstractmethod
    def get_settings(self) -> Settings:
        """Servidores soportados y si hay doblaje."""
