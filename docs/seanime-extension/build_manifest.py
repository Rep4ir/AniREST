"""Genera el JSON de extensión con el que Seanime instala AniREST como proveedor.

El manifiesto lleva el código de `provider.ts` en `payload`, con la URL base y los
ajustes del proveedor ya incrustados: `getSettings()` de Seanime es síncrono, así
que la lista de servidores no puede pedirse en tiempo de ejecución.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = Path(__file__).with_name("provider.ts")
DEFAULT_OUTPUT = Path(__file__).with_name("dist")
DEFAULT_BASE_URL = "http://localhost:8000"
VERSION = "1.0.0"

MARKERS = (
    "{{BASE_URL}}",
    "{{PROVIDER}}",
    "{{EPISODE_SERVERS}}",
    "{{SUPPORTS_DUB}}",
)


class BuildError(Exception):
    """Fallo de configuración al generar el manifiesto."""


def known_providers() -> list[str]:
    """Nombres de proveedor registrados en AniREST."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app.providers import discover, provider_names

    discover()
    return provider_names()


def fetch_settings(base_url: str, provider: str, timeout: float) -> dict[str, Any]:
    """Ajustes del proveedor según la propia API (`GET /{provider}/settings`)."""
    url = f"{base_url.rstrip('/')}/{provider}/settings"
    try:
        with urlopen(url, timeout=timeout) as response:
            data: Any = json.loads(response.read().decode("utf-8"))
    except (URLError, OSError, ValueError) as exc:
        raise BuildError(
            f"No se pudo leer {url}: {exc}. Arranca AniREST o pasa --servers."
        ) from exc
    if not isinstance(data, dict):
        raise BuildError(f"{url} no devolvió un objeto Settings")
    return data


def render_payload(
    template: str, provider: str, base_url: str, servers: list[str], supports_dub: bool
) -> str:
    """Incrusta base URL, proveedor y ajustes en el código del proveedor."""
    replacements = {
        "{{BASE_URL}}": base_url.rstrip("/"),
        "{{PROVIDER}}": provider,
        "{{EPISODE_SERVERS}}": json.dumps(servers, ensure_ascii=False),
        "{{SUPPORTS_DUB}}": "true" if supports_dub else "false",
    }
    payload = template
    for marker in MARKERS:
        payload = payload.replace(marker, replacements[marker])
    if "{{" in payload:
        raise BuildError("La plantilla tiene marcadores desconocidos")
    return payload


def build_manifest(
    provider: str,
    base_url: str,
    servers: list[str],
    supports_dub: bool,
    *,
    template: str,
    extension_id: str | None = None,
    name: str | None = None,
    lang: str = "es",
    manifest_uri: str = "",
) -> dict[str, Any]:
    """Manifiesto listo para guardar como `<id>.json`.

    `manifest_uri` es la URL pública desde la que Seanime descargará este mismo JSON:
    su botón *Install* la reenvía al servidor, así que vacía el alta falla.
    """
    return {
        "id": extension_id or f"anirest-{provider}",
        "name": name or f"AniREST · {provider}",
        "description": (
            f"Proveedor {provider} servido por AniREST ({base_url.rstrip('/')})."
        ),
        "manifestURI": manifest_uri,
        "version": VERSION,
        "author": "AniREST",
        "type": "onlinestream-provider",
        "language": "typescript",
        "lang": lang,
        "payload": render_payload(template, provider, base_url, servers, supports_dub),
    }


def payload_path(output: Path) -> Path:
    """Ruta del `.ts` gemelo, el que se pega en el Playground de Seanime."""
    return output.with_suffix(".ts")


def payload_summary(payload: str) -> str:
    """Resumen de tamaño del payload, para detectar un pegado truncado."""
    lines = payload.splitlines()
    last = lines[-1].strip() if lines else ""
    return (
        f"payload: {len(lines)} líneas, {len(payload)} caracteres, "
        f"termina en {last!r}"
    )


def http_url(value: str) -> str:
    """URL http(s) válida; Seanime descarga el manifiesto con `http.Get`."""
    if not value.startswith(("http://", "https://")):
        raise argparse.ArgumentTypeError(
            "la URL del manifiesto debe empezar por http:// o https://"
        )
    return value


def _servers(value: str) -> list[str]:
    servers = [item.strip() for item in value.split(",") if item.strip()]
    if not servers:
        raise argparse.ArgumentTypeError("la lista de servidores está vacía")
    return servers


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", help="proveedor de AniREST (p. ej. animelatinohd)")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--servers", type=_servers, help="servidores, separados por comas"
    )
    parser.add_argument(
        "--dub", action="store_true", help="soporta doblaje (solo con --servers)"
    )
    parser.add_argument("--id", dest="extension_id", default=None)
    parser.add_argument("--name", default=None)
    parser.add_argument("--lang", default="es")
    parser.add_argument(
        "--manifest-uri",
        type=http_url,
        default=None,
        help="URL desde la que Seanime descargará el JSON (obligatoria para instalar)",
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--out", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Genera el manifiesto y escribe `<dist>/<id>.json`."""
    args = parse_args(argv)

    if args.servers is None and args.dub:
        raise BuildError("--dub solo tiene sentido junto a --servers")

    registered = known_providers()
    if args.provider not in registered:
        disponibles = ", ".join(registered)
        raise BuildError(
            f"Proveedor desconocido: {args.provider}. Registrados: {disponibles}"
        )

    if args.servers is not None:
        servers, supports_dub = args.servers, args.dub
    else:
        settings = fetch_settings(args.base_url, args.provider, args.timeout)
        servers = [str(item) for item in settings.get("episodeServers") or []]
        supports_dub = bool(settings.get("supportsDub"))

    manifest = build_manifest(
        args.provider,
        args.base_url,
        servers,
        supports_dub,
        template=TEMPLATE.read_text(encoding="utf-8"),
        extension_id=args.extension_id,
        name=args.name,
        lang=args.lang,
        manifest_uri=args.manifest_uri or "",
    )

    output = args.out or DEFAULT_OUTPUT / f"{manifest['id']}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    payload_file = payload_path(output)
    payload_file.write_text(manifest["payload"], encoding="utf-8")
    print(output)
    print(payload_file)
    print(payload_summary(manifest["payload"]))
    if manifest["manifestURI"]:
        print(f"manifestURI: {manifest['manifestURI']}")
    else:
        print(
            "aviso: sin --manifest-uri, Seanime aceptará el 'Find' pero el botón "
            "'Install' fallará con 'unsupported protocol scheme \"\"'",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1) from error
