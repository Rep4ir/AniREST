"""Registro y comportamiento del proveedor de ejemplo."""

import pytest

from app.providers import PROVIDERS, build_providers, discover, provider_names
from app.providers.base import BaseProvider
from app.providers.mock import MockProvider
from app.schemas import EpisodeDetails, Media, SearchOptions, Settings
from app.transport.http_session import HttpSession


@pytest.fixture
def provider() -> MockProvider:
    return MockProvider(HttpSession())


def test_mock_registered_automatically() -> None:
    discover()
    assert "mock" in provider_names()
    assert PROVIDERS["mock"] is MockProvider


def test_build_providers_instantiates_registry() -> None:
    http = HttpSession()
    providers = build_providers(http)
    assert isinstance(providers["mock"], MockProvider)
    assert providers["mock"].http is http


def test_settings(provider: MockProvider) -> None:
    assert provider.get_settings() == Settings(
        episode_servers=["mock-server"], supports_dub=True
    )


@pytest.mark.asyncio
async def test_search_filters_by_query(provider: MockProvider) -> None:
    options = SearchOptions(
        media=Media(id=1, synonyms=[], is_adult=False), query="mock"
    )
    results = await provider.search(options)
    assert [r.id for r in results] == ["1"]
    assert results[0].sub_or_dub == "both"

    empty = await provider.search(options.model_copy(update={"query": "zzz"}))
    assert empty == []


@pytest.mark.asyncio
async def test_episodes_and_server(provider: MockProvider) -> None:
    episodes = await provider.find_episodes("1")
    assert [e.number for e in episodes] == [1, 2, 3]
    assert episodes[0].url.startswith("https://mock.local/")

    server = await provider.find_episode_server(episodes[0], "default")
    assert server.server == "mock-server"
    assert server.video_sources[0].type == "m3u8"

    named = await provider.find_episode_server(episodes[0], "alt")
    assert named.server == "alt"


@pytest.mark.asyncio
async def test_unknown_media_has_no_episodes(provider: MockProvider) -> None:
    assert await provider.find_episodes("404") == []


def test_subclass_registers_itself() -> None:
    class TempProvider(BaseProvider):
        name = "temp"

        async def search(self, options: SearchOptions):  # type: ignore[no-untyped-def]
            return []

        async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
            return []

        async def find_episode_server(self, episode: EpisodeDetails, server: str):  # type: ignore[no-untyped-def]
            raise NotImplementedError

        def get_settings(self) -> Settings:
            return Settings()

    try:
        assert PROVIDERS["temp"] is TempProvider
    finally:
        PROVIDERS.pop("temp", None)
