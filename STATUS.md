# Estado de AniREST

Foto del repositorio a 2026-12-14: qué está implementado, con qué tests se cubre y
qué falta por verificar. Si cambia el código, esta página cambia con él.

## Implementación por capa

| Componente | Estado | Dónde | Tests |
|---|---|---|---|
| App FastAPI, `/health`, errores uniformes | Implementado | `app/main.py`, `app/errors.py` | `test_health.py`, `test_api.py` |
| Modelos del contrato (camelCase) | Implementado | `app/schemas.py` | `test_schemas.py` |
| Endpoints de proveedor y `/stream` | Implementado | `app/api/routes.py` | `test_api.py`, `test_stream_endpoint.py` |
| Proxy de vídeo firmado | Implementado | `app/api/proxy.py` | `test_proxy.py` |
| Registro y descubrimiento de proveedores | Implementado | `app/providers/__init__.py`, `registry.py` | `test_providers.py` |
| Proveedor `mock` | Implementado | `app/providers/mock.py` | `test_api.py`, `test_providers.py` |
| Proveedor `animelatinohd` | Implementado | `app/providers/animelatinohd.py` | `test_provider_animelatinohd.py` |
| Caché en memoria y Redis con TTL | Implementado | `app/cache/` | `test_cache.py`, `test_redis_cache.py`, `test_cache_endpoints.py` |
| `HttpSession` (curl_cffi, reintentos) | Implementado | `app/transport/http_session.py` | `test_http_session.py` |
| Rate-limit por dominio | Implementado | `app/transport/ratelimit.py` | `test_ratelimit.py` |
| Detección de retos anti-bot | Implementado | `app/transport/antibot.py` | `test_antibot.py` |
| Cliente Byparr y flujo de reintento | Implementado | `app/transport/solver.py`, `http_session.py` | `test_solver.py`, `test_antibot_flow.py` |
| Caché de cookies `cf_clearance` | Implementado | `app/transport/cookies.py` | `test_cookies.py` |
| Extractores y resolución por host | Implementado | `app/extractors/` | `test_extractors.py`, `test_animelatinohd_extractor.py`, `test_byse_extractor.py`, `test_voe_extractor.py` |
| Comprobación de fuentes vivas | Implementado | `app/extractors/probe.py` | `test_source_probe.py` |
| Generador de manifiesto de la extensión | Implementado | `docs/seanime-extension/build_manifest.py` | `test_build_manifest.py` |
| Imagen y stack de despliegue | Implementado | `Dockerfile`, `docker-compose.yml`, `docs/DEPLOY.md` | `test_deploy.py` |
| Script de diagnóstico de CDN | Implementado | `scripts/probe_source.py` | `test_source_probe.py` |

`solver_error` (502) y el proxy (`/stream/proxy`) también tienen cobertura en
`test_solver.py` y `test_proxy.py`.

## Verificación manual registrada

Estas pruebas se hicieron contra una instancia real, no están automatizadas:

- Playground de Seanime: `search`, `findEpisodes` y `findEpisodeServer` devuelven
  datos y el `id` encadena entre llamadas.
- Reproducción en Seanime de varios episodios en SUB, LAT y CAST con Redis,
  Byparr y el proxy activos.
- API expuesta por Cloudflare Tunnel, con el puerto de la API abierto en el
  cortafuegos del servidor.

## Sin verificar

- Tiempos del anti-bot (primer acceso con reto frente a acceso con cookies
  cacheadas).
- La imagen Docker y el `docker-compose.yml` en el servidor real: el despliegue
  probado no usa el compose.
- Extractor de StreamTape: no hay fixture y los episodios revisados no lo usaban.
- Un espejo nuevo de VOE: el extractor reconoce VOE por contenido además de por
  host, pero solo hay fixture de un dominio.
- Valores de idioma distintos de `SUB`/`LAT`/`ESP` en el sitio.

## Huecos y limitaciones conocidas

- **`/extension` no existe en la imagen Docker.** `Dockerfile` copia solo `app/`,
  así que el montaje estático de `extension/` funciona al ejecutar desde el
  repositorio, no dentro del contenedor.
- **El proxy depende de los extractores.** En `app/api/routes.py` la reescritura de
  URLs ocurre dentro del bloque que solo se ejecuta con el resolver activo; con
  `ANIREST_EXTRACTORS_ENABLED=false` las fuentes salen con la URL original.
- **Sin autenticación.** Cualquiera que alcance la API puede usarla; si el hostname
  es público hace falta Cloudflare Access o un WAF.
- **Los segmentos de vídeo no se cachean** (ni en memoria ni en Redis).
- **Byse necesita `node`** en el `PATH` (o `ANIREST_NODE_BINARY`). Sin Node ese
  extractor falla; el resto sigue funcionando.
- **Tokens de CDN.** Las URLs de vídeo caducan y pueden quedar atadas a la sesión
  que las extrajo: por eso existe el proxy y por eso una URL copiada a mano suele
  dar 403.

## Cómo comprobarlo

```bash
curl localhost:4000/health
curl localhost:4000/providers
curl localhost:4000/extractors        # debe listar los cinco extractores
pytest -q                             # suite offline
ruff check .
```

`/extractors` es la forma rápida de saber si el despliegue incluye el código
nuevo: si solo aparece `ytdlp`, el proceso corre una versión anterior.

Los tests no acceden a Internet. Los extractores se prueban con capturas reales
de `tests/fixtures/`; si una fixture deja de servir, el README de su carpeta dice
qué mirar.
