"""Aplicación FastAPI de AniREST."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.cache import create_cache
from app.config import get_settings
from app.errors import AniRestError
from app.extractors import build_resolver
from app.providers import build_providers
from app.schemas import ErrorBody
from app.transport.cookies import CookieStore
from app.transport.http_session import HttpSession
from app.transport.ratelimit import DomainRateLimiter
from app.transport.solver import ByparrSolver


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Crea caché, transporte y proveedores al arrancar."""
    settings = get_settings()
    cache = create_cache(settings)
    solver = (
        ByparrSolver(settings.byparr_url, timeout=settings.byparr_timeout)
        if settings.byparr_url
        else None
    )
    http = HttpSession(
        impersonate=settings.http_impersonate,
        timeout=settings.http_timeout,
        retries=settings.http_retries,
        default_headers={"User-Agent": settings.http_user_agent},
        limiter=DomainRateLimiter(
            rate=settings.rate_limit_per_second,
            burst=settings.rate_limit_burst,
        ),
        solver=solver,
        cookie_store=CookieStore(cache, ttl=settings.cookie_ttl) if solver else None,
    )
    app.state.settings = settings
    app.state.http = http
    app.state.cache = cache
    app.state.solver = solver
    app.state.providers = build_providers(http)
    app.state.resolver = (
        build_resolver(settings.extractor_timeout, http)
        if settings.extractors_enabled
        else None
    )
    try:
        yield
    finally:
        await http.close()
        if solver is not None:
            await solver.close()
        await cache.close()


def create_app() -> FastAPI:
    """Construye la app con rutas y manejo de errores."""
    settings = get_settings()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)

    @app.exception_handler(AniRestError)
    async def handle_error(_: Request, exc: AniRestError) -> JSONResponse:
        body = ErrorBody(code=exc.code, message=exc.message, provider=exc.provider)
        return JSONResponse(
            status_code=exc.status_code,
            content=body.model_dump(by_alias=True, exclude_none=True),
        )

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Sonda de vida para despliegues."""
        return {"status": "ok"}

    app.include_router(router)
    extension_dir = Path(__file__).resolve().parent.parent / "extension"
    if extension_dir.is_dir():
        app.mount("/extension", StaticFiles(directory=extension_dir), name="extension")
    return app


app = create_app()
