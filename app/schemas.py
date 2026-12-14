"""Modelos Pydantic que replican el contrato de Seanime (JSON en camelCase).

Fuente: `docs/CONTRACT.md`, copiado de `online-streaming-provider.d.ts`.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

SubOrDub = Literal["sub", "dub", "both"]
VideoSourceType = Literal["mp4", "m3u8", "unknown"]


class ApiModel(BaseModel):
    """Base con alias camelCase y serialización sin campos nulos."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
    )


class FuzzyDate(ApiModel):
    year: int
    month: int | None = None
    day: int | None = None


class Media(ApiModel):
    id: int
    id_mal: int | None = None
    status: str | None = None
    format: str | None = None
    english_title: str | None = None
    romaji_title: str | None = None
    episode_count: int | None = None
    absolute_season_offset: int | None = None
    synonyms: list[str] = Field(default_factory=list)
    is_adult: bool = False
    start_date: FuzzyDate | None = None


class SearchOptions(ApiModel):
    media: Media
    query: str
    dub: bool = False
    year: int | None = None


class SearchResult(ApiModel):
    id: str
    title: str
    url: str
    sub_or_dub: SubOrDub = "sub"


class EpisodeDetails(ApiModel):
    id: str
    number: int
    url: str
    title: str | None = None


class VideoSubtitle(ApiModel):
    id: str
    url: str
    language: str
    is_default: bool = False


class VideoSource(ApiModel):
    url: str
    type: VideoSourceType
    quality: str
    label: str | None = None
    subtitles: list[VideoSubtitle] = Field(default_factory=list)


class EpisodeServer(ApiModel):
    server: str
    headers: dict[str, str] = Field(default_factory=dict)
    video_sources: list[VideoSource] = Field(default_factory=list)


class Settings(ApiModel):
    episode_servers: list[str] = Field(default_factory=list)
    supports_dub: bool = False


class ProviderSummary(ApiModel):
    name: str
    settings: Settings


class StreamResolution(ApiModel):
    url: str
    video_sources: list[VideoSource] = Field(default_factory=list)
    proxy_urls: dict[str, str] = Field(default_factory=dict)


class EpisodeLookup(ApiModel):
    id: str


class EpisodeServerRequest(ApiModel):
    episode: EpisodeDetails
    server: str = "default"


class ExtractorInfo(ApiModel):
    name: str
    hosts: list[str]
    timeout: float


class ErrorBody(ApiModel):
    code: str
    message: str
    provider: str | None = None
