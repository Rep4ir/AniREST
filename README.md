# AniREST

API REST personal que alimenta extensiones de Seanime con scraping rápido y
modular de sitios de anime. Prioridad: latencia baja.

## Estado actual

Implementado (fases 0 a 4 de `PLAN.md`):

- App FastAPI con `GET /health` y arranque/parada limpios.
- Modelos Pydantic v2 con alias camelCase fieles al contrato de Seanime
  (`app/schemas.py`, detalle en `docs/CONTRACT.md`).
- `BaseProvider` + registro automático de proveedores; proveedor `mock` con datos fijos.
- Endpoints `/providers`, `/{provider}/settings|search|episodes|episode-server`.
- Errores uniformes: 404 proveedor desconocido, 502 fallo del sitio, 504 timeout.
- Caché `MemoryCache` / `RedisCache` con TTL por recurso.
- `HttpSession` sobre `curl_cffi` con impersonate, reintentos y rate-limit por dominio.
- Anti-bot: detección de retos, cliente Byparr, caché de cookies `cf_clearance` por
  dominio y reintento automático una sola vez por dominio.

- Proveedor `animelatinohd` (fase 5): búsqueda en `/directorio?search=`, episodios en
  `/anime/{slug}` y reproductores en `/ver/{slug}/{n}`. Lee el *flight stream* de
  Next.js (`self.__next_f`), no selectores CSS. Expone los idiomas `SUB` y `LAT`;
  las fuentes salen como `type: "unknown"` hasta que la fase 7 (extractores)
  resuelva el `.m3u8`/`.mp4` real.

- Extractores (fase 7): `BaseExtractor` + registro por host, `YtdlpExtractor` como
  comodín (yt-dlp como librería) y `StreamResolver`, que cambia los embeds sin
  resolver de `/episode-server` por fuentes reales. `GET /stream?url=` para depurar.
- Extensión de Seanime (`docs/seanime-extension/`): `build_manifest.py` genera el
  JSON instalable que reenvía las cuatro llamadas del proveedor a AniREST.

- Despliegue (fase 8): `Dockerfile` (Python 3.12 + Node 18, multi-arquitectura),
  `docker-compose.yml` con API, Redis y Byparr, y guía en `docs/DEPLOY.md`.

Pendiente: probar los extractores contra hosts reales (7.4) y desplegar (8.4).

## Puesta en marcha

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # opcional
uvicorn app.main:app --reload
```

Sin `ANIREST_REDIS_URL` la caché vive en memoria del proceso.

Para el reproductor Byse hace falta además `node` >= 18 en el `PATH` (Debian/Ubuntu:
`apt-get install -y nodejs`; imagen oficial: `node:20-slim`). No se instala nada con
`pip`, así que funciona igual en x86_64 y ARM64.

## Despliegue

```bash
docker compose up -d --build
```

Levanta la API en `:8000` con Redis y Byparr como servicios aparte (el
contenedor de la API no lleva Redis dentro). La guía completa —Coolify,
Cloudflare Tunnel, variables de entorno y comprobaciones— está en
`docs/DEPLOY.md`.

## Anti-bot (Byparr)

```bash
docker run -d --name byparr -p 8191:8191 ghcr.io/thephaseless/byparr:latest
```

Con `ANIREST_BYPARR_URL=http://localhost:8191`, `HttpSession` hace:

1. Pide la URL con `curl_cffi`. Si la respuesta no es un reto, la devuelve.
2. Si detecta reto (`cf-mitigated: challenge`, o 403/429/503 con firma de Cloudflare),
   llama a Byparr una vez por dominio y guarda las cookies y el user-agent.
3. Repite la petición con esas cookies. Si sigue habiendo reto, responde 502.

Las cookies se cachean 1 h (acotado a 30 min–2 h) porque `cf_clearance` va atado a
IP + user-agent: Byparr debe salir por la misma IP que la API.

## Probar el proveedor de ejemplo

```bash
curl localhost:8000/providers
curl localhost:8000/mock/settings
curl -X POST localhost:8000/mock/search -H 'content-type: application/json' \
  -d '{"media":{"id":1,"synonyms":[],"isAdult":false},"query":"mock"}'
curl -X POST localhost:8000/mock/episodes -H 'content-type: application/json' \
  -d '{"id":"1"}'
```

## Tests

```bash
pytest -q
ruff check .
```

Los tests no acceden a Internet: el transporte se prueba con dobles y Redis con
`fakeredis`. El test de la página de reto real se salta mientras no exista
`tests/fixtures/cloudflare/animelatinohd-challenge.html` (ver el README de esa carpeta).

## Proveedor animelatinohd

El sitio está detrás de Cloudflare y usa Next.js (App Router): los datos viajan
en el *flight stream* de la página, dentro de `self.__next_f.push([1, "<json>"])`.
El proveedor concatena esos trozos y busca la clave `data`.

```
/search   -> GET {base}/directorio?search=<query>   (data: [{slug, name, poster, ...}])
/episodes -> GET {base}/anime/<slug>                (data.episodes[].number)
/stream   -> GET {base}/ver/<slug>/<n>              (data.players[].bridge_url)
```

Cada reproductor trae `language` (`SUB`/`LAT`), `server_name` (Epsilon, Delta,
Gamma...) y `bridge_url`, que apunta a `website.animelatinohd.com`. Esa URL es una
página de reproductor, no un vídeo: la fase 7 la resolverá y el proveedor ya
devuelve `Referer` en `EpisodeServer.headers`, que es lo que exige ese host.

Servidores (`episodeServers`): `SUB` y `LAT`, los mismos nombres que usa el sitio.
Las fixtures de `tests/fixtures/` son capturas reales del 2026-12-10 y 2026-12-11.

## Extractores de vídeo

`/episode-server` devuelve el embed del sitio tal cual (`type: "unknown"`) cuando el
proveedor no sabe resolverlo; el `StreamResolver` intenta convertirlo con el
extractor del host. Sin extractor específico, se usa yt-dlp como comodín.

Los embeds de animelatinohd no los entiende yt-dlp (`Unsupported URL`), así que hay
extractores propios que comparten sesión HTTP con impersonación de Chrome:

| Extractor | Hosts | Qué hace |
|---|---|---|
| `animelatinohd-bridge` | `website.animelatinohd.com` | abre el bridge con `Referer`, sigue el `<iframe>` y busca el vídeo |
| `lulustream` | `lplaygo.com`, `luplaylu.com`, `lulustream.com` | desempaqueta el script del *packer* y devuelve el `file:` del reproductor |
| `byse` | `byseraguci.com` | pide las fuentes a la API del reproductor, resuelve su proof-of-work y descifra el playback |

Los tres acaban en el `master.m3u8` firmado del CDN, así que `/stream` responde
`videoSources: [{type: "m3u8"}]`. Las fixtures están en
`tests/fixtures/animelatinohd/bridge.html`, `bridge-byse.html`,
`tests/fixtures/lulustream/player.html` y `tests/fixtures/byse/`.

### Byse

animelatinohd alterna dos reproductores: LuluStream y Byse. El de Byse es una SPA
(`/e/<code>`) sin vídeo en el HTML, así que el bridge delega en el extractor
`byse` cuando el `iframe` apunta ahí. El extractor repite los pasos del navegador:
`/embed/details` → `/embed/settings` → `/embed/captcha` (proof-of-work de 16 bits)
→ `/embed/captcha/verify` → `/embed/playback`. El playback llega cifrado en
AES-256-GCM; la clave son dos trozos de `key_parts` elegidos por `version`, y del
JSON descifrado sale el `.m3u8`.

El proof-of-work se resuelve con **Node** (`app/extractors/byse_pow.js`: 2-6 s según
la suerte del nonce); en Python puro tardaba ~200 s. Python solo lanza el proceso,
le pasa `{nonce, difficulty, budgetMs}` por stdin y lee el contador por stdout, así
que sirve cualquier arquitectura con un `node` >= 18 en el `PATH` (x86_64, aarch64,
ARM64). Si el binario no se llama `node` o no está en el `PATH`, se apunta con
`ANIREST_NODE_BINARY` (por ejemplo `/usr/local/bin/node20`). Sin él, Byse falla con
`Falta 'node' ... para resolver el reto de Byse`; el resto de proveedores sigue
funcionando.

El CDN del `.m3u8` exige `Referer`: con `https://www.animelatinohd.com/` devuelve
200 y el manifiesto; si la primera petición de una firma va sin `Referer` (o con uno
distinto) responde 403 y esa firma queda inservible, hay que pedir otra. El proveedor
ya manda ese `Referer` en `EpisodeServer.headers`, así que el reproductor que lo
respete funciona; si no lo respeta, el 403 aparece al abrir el vídeo (fase 7.4/7.5).

Ejemplo:

```bash
curl "localhost:8000/stream?url=https://host/e/abc&referer=https://www.animelatinohd.com/"
```

Se desactivan con `ANIREST_EXTRACTORS_ENABLED=false`; el timeout por intento es
`ANIREST_EXTRACTOR_TIMEOUT` (20 s por defecto; Byse usa 35 porque suma el reto).
Cuando un extractor falla, el aviso
queda en el log (`Sin resolver <url>: <error>`) y la respuesta mantiene el embed.

`/episode-server` comprueba antes de responder que cada fuente devuelve vídeo
(`GET` con `Range` corto para `.m3u8`, `HEAD` para el resto) y descarta las que no,
para que un CDN caído no deje el reproductor sin nada. El tope por fuente es
`ANIREST_SOURCE_PROBE_TIMEOUT` (4 s por defecto) y `0` desactiva la comprobación.

`GET /extractors` lista los extractores cargados en el proceso (nombre, hosts,
timeout). Sirve para confirmar que el despliegue incluye el código nuevo:

```bash
curl "localhost:8000/extractors"
```

`yt-dlp` confía solo en certifi. Si el entorno define `SSL_CERT_FILE`,
`CURL_CA_BUNDLE` o `REQUESTS_CA_BUNDLE` (proxy que re-firma el TLS, almacén
corporativo), el extractor le pasa `compat_opts: {"no-certifi"}` para que use ese
almacén; si no, el fallo es `CERTIFICATE_VERIFY_FAILED`.

## Instalar la extensión en Seanime

```bash
python docs/seanime-extension/build_manifest.py animelatinohd \
  --base-url http://localhost:8000 \
  --manifest-uri http://192.168.1.136:8099/anirest-animelatinohd.json
python -m http.server 8099 --directory docs/seanime-extension/dist
```

El payload de la extensión pide `/stream` si `/episode-server` devuelve fuentes
`type: "unknown"`, así que un AniREST antiguo (sin extractores) tampoco deja el
reproductor en negro: la extensión resuelve el embed por su cuenta.

`--manifest-uri` es la URL desde la que Seanime descarga el JSON y debe ser
alcanzable por Seanime; sin ella su botón *Install* falla con
`Get "": unsupported protocol scheme ""`. Genera
`docs/seanime-extension/dist/anirest-animelatinohd.json`, que se instala en
Seanime como extensión *Online Streaming*. Detalle en `docs/seanime-extension/README.md`.

## Añadir un proveedor

1. Crea `app/providers/<sitio>.py`.
2. Declara `class MiSitio(BaseProvider)` con `name = "<sitio>"` e implementa
   `search`, `find_episodes`, `find_episode_server` y `get_settings`.
3. Usa solo `self.http` para las peticiones (nada de `requests` ni `curl_cffi`).

El registro y el router se actualizan solos: no hay que tocar `app/api/`.
