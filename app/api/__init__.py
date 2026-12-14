"""Routers HTTP de AniREST."""

from fastapi import APIRouter

from app.api.proxy import router as proxy_router
from app.api.routes import router as routes_router

router = APIRouter()
router.include_router(proxy_router)
router.include_router(routes_router)

__all__ = ["router"]
