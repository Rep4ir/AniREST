"""Configuración de la aplicación, leída de variables de entorno y `.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

SECOND = 1
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE


class AppSettings(BaseSettings):
    """Ajustes globales de AniREST."""

    model_config = SettingsConfigDict(
        env_prefix="ANIREST_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AniREST"
    debug: bool = False

    redis_url: str = ""

    http_timeout: float = 15.0
    http_retries: int = 2
    http_impersonate: str = "chrome"
    http_user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )

    rate_limit_per_second: float = 4.0
    rate_limit_burst: int = 8

    search_ttl: int = 3 * HOUR
    episodes_ttl: int = 3 * HOUR
    stream_ttl: int = 10 * MINUTE
    cookie_ttl: int = HOUR

    extractors_enabled: bool = True
    extractor_timeout: float = 20.0
    source_probe_timeout: float = 4.0
    node_binary: str = "node"

    proxy_base_url: str = ""
    proxy_secret: str = ""
    proxy_hosts: str = ""
    proxy_referer: str = ""
    proxy_link_ttl: int = 6 * HOUR

    byparr_url: str = ""
    byparr_timeout: float = 60.0


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Devuelve la configuración cacheada del proceso."""
    return AppSettings()
