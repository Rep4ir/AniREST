"""Proveedor de ejemplo con datos fijos, sin red."""

from app.providers.base import BaseProvider
from app.schemas import (
    EpisodeDetails,
    EpisodeServer,
    SearchOptions,
    SearchResult,
    Settings,
    VideoSource,
)

_CATALOG: dict[str, dict[str, object]] = {
    "1": {
        "title": "Mock Anime",
        "episodes": 3,
    }
}


class MockProvider(BaseProvider):
    """Datos deterministas para probar la cadena completa."""

    name = "mock"

    def get_settings(self) -> Settings:
        return Settings(episode_servers=["mock-server"], supports_dub=True)

    async def search(self, options: SearchOptions) -> list[SearchResult]:
        needle = options.query.strip().lower()
        results: list[SearchResult] = []
        for media_id, entry in _CATALOG.items():
            title = str(entry["title"])
            if needle and needle not in title.lower():
                continue
            results.append(
                SearchResult(
                    id=media_id,
                    title=title,
                    url=f"https://mock.local/anime/{media_id}",
                    sub_or_dub="both",
                )
            )
        return results

    async def find_episodes(self, provider_media_id: str) -> list[EpisodeDetails]:
        entry = _CATALOG.get(provider_media_id)
        if entry is None:
            return []
        count = int(entry["episodes"])  # type: ignore[arg-type]
        return [
            EpisodeDetails(
                id=f"{provider_media_id}-{number}",
                number=number,
                url=f"https://mock.local/anime/{provider_media_id}/episode/{number}",
                title=f"Episode {number}",
            )
            for number in range(1, count + 1)
        ]

    async def find_episode_server(
        self, episode: EpisodeDetails, server: str
    ) -> EpisodeServer:
        return EpisodeServer(
            server="mock-server" if server == "default" else server,
            headers={"Referer": "https://mock.local/"},
            video_sources=[
                VideoSource(
                    url=f"https://mock.local/stream/{episode.id}.m3u8",
                    type="m3u8",
                    quality="1080p",
                    subtitles=[],
                )
            ],
        )
