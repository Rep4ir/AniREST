"""Errores de dominio traducidos a respuestas HTTP uniformes."""

from typing import ClassVar


class AniRestError(Exception):
    """Error con código HTTP y código de error estables."""

    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"

    def __init__(self, message: str, *, provider: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider


class ProviderNotFound(AniRestError):
    """El proveedor pedido no está registrado."""

    status_code = 404
    code = "provider_not_found"


class ProviderError(AniRestError):
    """El sitio de origen falló o devolvió datos inutilizables."""

    status_code = 502
    code = "provider_error"


class ExtractorError(AniRestError):
    """Ningún extractor pudo convertir el embed en fuentes de vídeo."""

    status_code = 502
    code = "extractor_error"


class ProviderTimeout(AniRestError):
    """El sitio de origen no respondió a tiempo."""

    status_code = 504
    code = "provider_timeout"
