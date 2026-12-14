"""Endpoints HTTP que exponen el contrato de Seanime."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Request

from app.api.proxy import proxy_server, proxy_urls
from app.errors import AniRestError, ExtractorError, ProviderError, ProviderNotFound
from app.extractors.probe import drop_dead_sources
from app.providers.base import BaseProvider
from app.schemas import (
    EpisodeDetails,
    EpisodeLookup,
    EpisodeServer,
    EpisodeServerRequest,
    ExtractorInfo,
    ProviderSummary,
    SearchOptions,
    SearchResult,
    Settings,
    StreamResolution,
)

router = APIRouter()


def _provider(request: Request, name: str) -> BaseProvider:
    providers: dict[str, BaseProvider] = request.app.state.providers
    try:
        return providers[name]
    except KeyError as exc:
        raise ProviderNotFound(f"Proveedor desconocido: {name}", provider=name) from exc


async def _run(provider: str, awaitable: Any) -> Any:
    try:
        return await awaitable
    except AniRestError:
        raise
    except Exception as exc:
        raise ProviderError(f"{provider}: {exc}", provider=provider) from exc


def _digest(payload: Any) -> str:
    if hasattr(payload, "model_dump_json"):
        raw = payload.model_dump_json(by_alias=True)
    else:
        raw = str(payload)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _dump_list(items: list[Any]) -> list[dict[str, Any]]:
    return [item.model_dump(mode="json", by_alias=True) for item in items]


@router.get("/providers", response_model=list[ProviderSummary])
async def list_providers(request: Request) -> list[ProviderSummary]:
    """Lista los proveedores disponibles y sus ajustes."""
    providers: dict[str, BaseProvider] = request.app.state.providers
    return [
        ProviderSummary(name=name, settings=provider.get_settings())
        for name, provider in providers.items()
    ]


@router.get("/{provider_name}/settings", response_model=Settings)
async def provider_settings(provider_name: str, request: Request) -> Settings:
    """Ajustes del proveedor: servidores y soporte de doblaje."""
    return _provider(request, provider_name).get_settings()


@router.post("/{provider_name}/search", response_model=list[SearchResult])
async def search(
    provider_name: str, options: SearchOptions, request: Request
) -> list[SearchResult]:
    """Busca títulos en el sitio del proveedor."""
    provider = _provider(request, provider_name)
    settings = request.app.state.settings
    cache = request.app.state.cache
    key = f"{provider_name}:search:{_digest(options)}"

    cached = await cache.get_json(key)
    if cached is not None:
        return [SearchResult.model_validate(item) for item in cached]

    results = await _run(provider_name, provider.search(options))
    await cache.set_json(key, _dump_list(results), settings.search_ttl)
    return results


@router.post("/{provider_name}/episodes", response_model=list[EpisodeDetails])
async def episodes(
    provider_name: str, lookup: EpisodeLookup, request: Request
) -> list[EpisodeDetails]:
    """Lista los episodios de un título."""
    provider = _provider(request, provider_name)
    settings = request.app.state.settings
    cache = request.app.state.cache
    key = f"{provider_name}:episodes:{_digest(lookup)}"

    cached = await cache.get_json(key)
    if cached is not None:
        return [EpisodeDetails.model_validate(item) for item in cached]

    found = await _run(provider_name, provider.find_episodes(lookup.id))
    await cache.set_json(key, _dump_list(found), settings.episodes_ttl)
    return found


@router.post("/{provider_name}/episode-server", response_model=EpisodeServer)
async def episode_server(
    provider_name: str, payload: EpisodeServerRequest, request: Request
) -> EpisodeServer:
    """Resuelve las fuentes de vídeo de un episodio."""
    provider = _provider(request, provider_name)
    settings = request.app.state.settings
    cache = request.app.state.cache
    key = f"{provider_name}:stream:{_digest(payload)}"

    cached = await cache.get_json(key)
    if cached is not None:
        return EpisodeServer.model_validate(cached)

    result = await _run(
        provider_name, provider.find_episode_server(payload.episode, payload.server)
    )
    resolver = request.app.state.resolver
    if resolver is not None:
        result = await resolver.resolve_server(result)
        sources = await drop_dead_sources(
            result.video_sources,
            request.app.state.http,
            headers=result.headers,
            budget=settings.source_probe_timeout,
        )
        result = result.model_copy(update={"video_sources": sources})
        result = proxy_server(settings, result)
    await cache.set_json(
        key, result.model_dump(mode="json", by_alias=True), settings.stream_ttl
    )
    return result


@router.get("/extractors", response_model=list[ExtractorInfo])
async def list_extractors(request: Request) -> list[ExtractorInfo]:
    """Extractores cargados: sirve para comprobar que el despliegue está al día."""
    resolver = request.app.state.resolver
    if resolver is None:
        return []
    return [
        ExtractorInfo(
            name=extractor.name,
            hosts=list(extractor.hosts),
            timeout=extractor.timeout,
        )
        for extractor in resolver.extractors
    ]


@router.get("/stream", response_model=StreamResolution)
async def stream(
    url: str, request: Request, referer: str | None = None
) -> StreamResolution:
    """Depuración: convierte la URL de un embed en fuentes de vídeo."""
    resolver = request.app.state.resolver
    if resolver is None:
        raise ExtractorError("Los extractores están desactivados")
    settings = request.app.state.settings
    cache = request.app.state.cache
    key = f"stream:{_digest(f'{url}|{referer}')}"

    cached = await cache.get_json(key)
    if cached is not None:
        return StreamResolution.model_validate(cached)

    sources = await resolver.resolve(url, referer)
    result = StreamResolution(
        url=url, video_sources=sources, proxy_urls=proxy_urls(settings, sources)
    )
    await cache.set_json(
        key, result.model_dump(mode="json", by_alias=True), settings.stream_ttl
    )
    return result
