"""Comprobaciones offline de los artefactos de despliegue."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
DEPLOY = (ROOT / "docs" / "DEPLOY.md").read_text(encoding="utf-8")


def test_image_is_multiarch_python() -> None:
    assert "FROM python:3.12-slim" in DOCKERFILE


def test_image_installs_node_for_byse() -> None:
    assert "nodejs" in DOCKERFILE
    assert "npm" not in DOCKERFILE


def test_image_copies_the_whole_app() -> None:
    assert "COPY app ./app" in DOCKERFILE
    assert "COPY requirements.txt" in DOCKERFILE


def test_image_runs_without_privileges() -> None:
    assert "useradd" in DOCKERFILE
    assert "USER anirest" in DOCKERFILE


def test_image_has_healthcheck_and_uvicorn() -> None:
    assert "HEALTHCHECK" in DOCKERFILE
    assert "/health" in DOCKERFILE
    assert "app.main:app" in DOCKERFILE


def test_api_image_does_not_run_redis() -> None:
    assert "redis-server" not in DOCKERFILE
    assert "redis:" not in DOCKERFILE


def test_dockerignore_keeps_runtime_code() -> None:
    ignored = {line.strip() for line in DOCKERIGNORE if line.strip()}
    assert "tests" in ignored
    assert ".env" in ignored
    assert "app" not in ignored
    assert "app/" not in ignored
    assert "*.py" not in ignored


def test_compose_declares_the_three_services() -> None:
    assert "api:" in COMPOSE
    assert "redis:" in COMPOSE
    assert "byparr:" in COMPOSE


def test_compose_wires_redis_and_byparr() -> None:
    assert "redis://redis:6379/0" in COMPOSE
    assert "http://byparr:8191" in COMPOSE
    assert "redis:7-alpine" in COMPOSE
    assert "ghcr.io/thephaseless/byparr" in COMPOSE


def test_compose_exposes_api_and_waits_for_redis() -> None:
    assert '"8000:8000"' in COMPOSE
    assert "service_healthy" in COMPOSE


def test_deploy_guide_covers_coolify_and_tunnel() -> None:
    assert "Coolify" in DEPLOY
    assert "Cloudflare Tunnel" in DEPLOY
    assert "/extractors" in DEPLOY
