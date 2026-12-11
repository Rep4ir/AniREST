"""Tests del generador de manifiestos de la extensión de Seanime."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "docs" / "seanime-extension" / "build_manifest.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_manifest", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = _load()
TEMPLATE = builder.TEMPLATE.read_text(encoding="utf-8")


def test_render_payload_without_markers() -> None:
    payload = builder.render_payload(
        TEMPLATE, "animelatinohd", "http://host:8000/", ["SUB", "LAT"], True
    )

    assert "{{" not in payload
    assert 'const ANIREST_BASE_URL = "http://host:8000"' in payload
    assert 'const ANIREST_PROVIDER = "animelatinohd"' in payload
    assert 'episodeServers: ["SUB", "LAT"]' in payload
    assert "supportsDub: true" in payload
    assert "class Provider" in payload
    for method in ("getSettings", "search", "findEpisodes", "findEpisodeServer"):
        assert f"{method}(" in payload


def test_render_payload_rejects_unknown_marker() -> None:
    with pytest.raises(builder.BuildError):
        builder.render_payload("x {{OTRO}}", "p", "http://h", [], False)


def test_build_manifest_fields() -> None:
    manifest = builder.build_manifest(
        "mock", "http://localhost:8000", ["server1"], False, template=TEMPLATE
    )

    assert manifest["id"] == "anirest-mock"
    assert manifest["type"] == "onlinestream-provider"
    assert manifest["language"] == "typescript"
    assert manifest["lang"] == "es"
    assert manifest["manifestURI"] == ""
    assert "mock" in manifest["description"]
    assert '"server1"' in manifest["payload"]


def test_build_manifest_includes_manifest_uri() -> None:
    manifest = builder.build_manifest(
        "mock",
        "http://localhost:8000",
        ["server1"],
        False,
        template=TEMPLATE,
        manifest_uri="http://192.168.1.136:8099/anirest-mock.json",
    )

    assert manifest["manifestURI"] == "http://192.168.1.136:8099/anirest-mock.json"


def test_payload_resolves_unresolved_sources() -> None:
    payload = builder.render_payload(
        TEMPLATE, "mock", "http://host:8000/", ["SUB", "LAT"], True
    )

    assert "/stream?url=" in payload
    assert 'type === "unknown"' in payload
    assert "/episode-server" in payload


def test_main_writes_manifest_uri(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "mock.json"

    builder.main(
        [
            "mock",
            "--servers",
            "server1",
            "--manifest-uri",
            "http://192.168.1.136:8099/anirest-mock.json",
            "--out",
            str(out),
        ]
    )

    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert manifest["manifestURI"] == "http://192.168.1.136:8099/anirest-mock.json"
    assert "manifestURI: http://192.168.1.136:8099" in capsys.readouterr().out


def test_main_warns_without_manifest_uri(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    builder.main(["mock", "--servers", "server1", "--out", str(tmp_path / "mock.json")])

    assert "Install" in capsys.readouterr().err


def test_main_rejects_non_http_manifest_uri(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        builder.main(
            [
                "mock",
                "--servers",
                "server1",
                "--manifest-uri",
                "/srv/anirest-mock.json",
                "--out",
                str(tmp_path / "mock.json"),
            ]
        )


def test_main_writes_manifest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "mock.json"

    code = builder.main(
        [
            "mock",
            "--base-url",
            "http://192.168.1.136:8000",
            "--servers",
            "server1,server2",
            "--dub",
            "--out",
            str(out),
        ]
    )

    assert code == 0
    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert manifest["payload"].count("http://192.168.1.136:8000") == 1
    assert '"server1", "server2"' in manifest["payload"]
    assert "supportsDub: true" in manifest["payload"]
    assert str(out) in capsys.readouterr().out


def test_main_writes_payload_ts_next_to_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "mock.json"

    builder.main(["mock", "--servers", "server1", "--out", str(out)])

    payload_file = out.with_suffix(".ts")
    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert payload_file.exists()
    assert payload_file.read_text(encoding="utf-8") == manifest["payload"]
    salida = capsys.readouterr().out
    assert str(payload_file) in salida
    assert "líneas" in salida and "caracteres" in salida


def test_payload_summary_reports_last_line() -> None:
    resumen = builder.payload_summary("class Provider {\n}\n")

    assert "2 líneas" in resumen
    assert "termina en '}'" in resumen


def test_main_uses_api_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, str]] = []

    def fake_settings(
        base_url: str, provider: str, timeout: float
    ) -> dict[str, object]:
        calls.append((base_url, provider))
        return {"episodeServers": ["SUB", "LAT"], "supportsDub": True}

    monkeypatch.setattr(builder, "fetch_settings", fake_settings)
    out = tmp_path / "animelatinohd.json"

    builder.main(["animelatinohd", "--out", str(out)])

    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert calls == [(builder.DEFAULT_BASE_URL, "animelatinohd")]
    assert '"SUB", "LAT"' in manifest["payload"]
    assert "supportsDub: true" in manifest["payload"]


def test_main_rejects_unknown_provider(tmp_path: Path) -> None:
    with pytest.raises(builder.BuildError, match="Proveedor desconocido"):
        builder.main(["no-existe", "--servers", "x", "--out", str(tmp_path / "x.json")])


def test_main_rejects_dub_without_servers(tmp_path: Path) -> None:
    with pytest.raises(builder.BuildError, match="--dub"):
        builder.main(["mock", "--dub", "--out", str(tmp_path / "x.json")])


def test_fetch_settings_reports_unreachable_api() -> None:
    with pytest.raises(builder.BuildError, match="No se pudo leer"):
        builder.fetch_settings("http://127.0.0.1:9", "mock", 0.5)
