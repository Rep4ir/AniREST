"""Contrato HTTP: endpoints, errores uniformes y código de estado."""

import pytest
from fastapi.testclient import TestClient

SEARCH_BODY = {
    "media": {"id": 1, "synonyms": [], "isAdult": False},
    "query": "mock",
    "dub": False,
}


def test_list_providers(client: TestClient) -> None:
    response = client.get("/providers")
    assert response.status_code == 200
    providers = {entry["name"]: entry["settings"] for entry in response.json()}
    assert providers["mock"] == {
        "episodeServers": ["mock-server"],
        "supportsDub": True,
    }


def test_provider_settings(client: TestClient) -> None:
    response = client.get("/mock/settings")
    assert response.status_code == 200
    assert response.json()["episodeServers"] == ["mock-server"]


def test_search_endpoint(client: TestClient) -> None:
    response = client.post("/mock/search", json=SEARCH_BODY)
    assert response.status_code == 200
    assert response.json()[0]["subOrDub"] == "both"
    assert response.json()[0]["id"] == "1"


def test_search_rejects_missing_media(client: TestClient) -> None:
    response = client.post("/mock/search", json={"query": "mock"})
    assert response.status_code == 422


def test_episodes_endpoint(client: TestClient) -> None:
    response = client.post("/mock/episodes", json={"id": "1"})
    assert response.status_code == 200
    assert [episode["number"] for episode in response.json()] == [1, 2, 3]


def test_episode_server_endpoint(client: TestClient) -> None:
    body = {
        "episode": {
            "id": "1-1",
            "number": 1,
            "url": "https://mock.local/anime/1/episode/1",
        },
        "server": "default",
    }
    response = client.post("/mock/episode-server", json=body)
    assert response.status_code == 200
    payload = response.json()
    assert payload["server"] == "mock-server"
    assert payload["videoSources"][0]["url"].endswith("1-1.m3u8")


def test_unknown_provider_returns_404(client: TestClient) -> None:
    response = client.get("/nope/settings")
    assert response.status_code == 404
    assert response.json() == {
        "code": "provider_not_found",
        "message": "Proveedor desconocido: nope",
        "provider": "nope",
    }


def test_provider_failure_returns_502(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = client.app.state.providers["mock"]  # type: ignore[attr-defined]

    async def boom(_: object) -> list[object]:
        raise RuntimeError("sitio caído")

    monkeypatch.setattr(provider, "search", boom)
    response = client.post("/mock/search", json=SEARCH_BODY)
    assert response.status_code == 502
    body = response.json()
    assert body["code"] == "provider_error"
    assert body["provider"] == "mock"
    assert "sitio caído" in body["message"]
