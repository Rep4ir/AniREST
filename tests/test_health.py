"""Pruebas del esqueleto de la app."""

from fastapi.testclient import TestClient


def test_health_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_available(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200


def test_extension_manifest_is_served(client) -> None:  # type: ignore[no-untyped-def]
    response = client.get("/extension/anirest-animelatinohd.json")
    assert response.status_code == 200
    assert response.json()["manifestURI"].endswith(
        "/extension/anirest-animelatinohd.json"
    )
