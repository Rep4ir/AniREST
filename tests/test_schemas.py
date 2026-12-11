"""Serialización camelCase fiel al contrato de Seanime."""

import pytest
from pydantic import ValidationError

from app.schemas import (
    EpisodeDetails,
    EpisodeServer,
    Media,
    SearchOptions,
    SearchResult,
    Settings,
    VideoSource,
    VideoSubtitle,
)


def test_search_result_uses_camel_case() -> None:
    result = SearchResult(id="1", title="X", url="https://e/1", sub_or_dub="both")
    assert result.model_dump(by_alias=True) == {
        "id": "1",
        "title": "X",
        "url": "https://e/1",
        "subOrDub": "both",
    }


def test_settings_matches_contract() -> None:
    settings = Settings(episode_servers=["a"], supports_dub=True)
    dumped = settings.model_dump(by_alias=True)
    assert dumped == {"episodeServers": ["a"], "supportsDub": True}


def test_episode_server_serialization() -> None:
    server = EpisodeServer(
        server="kwik",
        headers={"Referer": "https://e/"},
        video_sources=[
            VideoSource(
                url="https://e/v.m3u8",
                type="m3u8",
                quality="1080p",
                subtitles=[
                    VideoSubtitle(
                        id="1", url="https://e/s.vtt", language="es", is_default=True
                    )
                ],
            )
        ],
    )
    payload = server.model_dump(by_alias=True, exclude_none=True)
    assert payload["videoSources"][0]["type"] == "m3u8"
    assert payload["videoSources"][0]["subtitles"][0]["isDefault"] is True
    assert "label" not in payload["videoSources"][0]


def test_media_parses_camel_case_input() -> None:
    media = Media.model_validate(
        {
            "id": 21,
            "idMal": 21,
            "englishTitle": "One Piece",
            "romajiTitle": "One Piece",
            "episodeCount": 1000,
            "absoluteSeasonOffset": 0,
            "synonyms": [],
            "isAdult": False,
            "startDate": {"year": 1999, "month": 10, "day": 20},
        }
    )
    assert media.episode_count == 1000
    assert media.start_date is not None
    assert media.start_date.year == 1999


def test_search_options_requires_media() -> None:
    options = SearchOptions.model_validate(
        {"media": {"id": 1, "synonyms": [], "isAdult": False}, "query": "naruto"}
    )
    assert options.dub is False
    assert options.media.id == 1

    with pytest.raises(ValidationError):
        SearchOptions.model_validate({"query": "naruto"})


def test_unknown_video_type_rejected() -> None:
    with pytest.raises(ValidationError):
        VideoSource(url="u", type="flv", quality="480p")


def test_episode_details_requires_url() -> None:
    with pytest.raises(ValidationError):
        EpisodeDetails.model_validate({"id": "1", "number": 1})
