# Despliegue de AniREST

AniREST es un contenedor sin estado: el vídeo, los proveedores y los extractores
corren dentro de la API, y Redis y Byparr son servicios aparte. La imagen es
multi-arquitectura (x86_64 y ARM64) porque la base es Debian Bookworm y Node se
instala desde `apt`.

Archivos implicados:

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Imagen de la API (Python 3.12 + Node 18, usuario sin privilegios, healthcheck). |
| `docker-compose.yml` | Stack local o de VPS: `api` + `redis` + `byparr`. |
| `.dockerignore` | Deja fuera tests, docs y `.env` de la imagen. |

## Variables de entorno

Todas llevan el prefijo `ANIREST_` y se leen de `.env` o del entorno del
contenedor. Las que importan en un despliegue:

| Variable | Por defecto | Notas |
|---|---|---|
| `ANIREST_REDIS_URL` | vacío | Vacío = caché en memoria del proceso. Con Redis: `redis://redis:6379/0`. |
| `ANIREST_BYPARR_URL` | vacío | Vacío = anti-bot desactivado. En compose: `http://byparr:8191`. |
| `ANIREST_HTTP_IMPERSONATE` | `chrome` | Perfil TLS de `curl_cffi`. |
| `ANIREST_HTTP_TIMEOUT` | `15` | Segundos por petición al sitio. |
| `ANIREST_HTTP_RETRIES` | `2` | Reintentos simples. |
| `ANIREST_EXTRACTORS_ENABLED` | `true` | `false` deja los embeds sin resolver. |
| `ANIREST_EXTRACTOR_TIMEOUT` | `20` | No lo bajes: Byse suma el proof-of-work y el resolver añade 5 s de margen. |
| `ANIREST_SOURCE_PROBE_TIMEOUT` | `4` | Segundos por fuente al comprobar que responde en `/episode-server`. `0` desactiva la comprobación. |
| `ANIREST_NODE_BINARY` | `node` | Ruta a Node si no está en el `PATH` o se llama distinto. |
| `ANIREST_BYPARR_TIMEOUT` | `60` | Lo que puede tardar Byparr en resolver un reto. |
| `ANIREST_COOKIE_TTL` | `3600` | Vida de las cookies `cf_clearance` (30 min–2 h). |

No hace falta definir `ANIREST_EXTRACTOR_TIMEOUT` en compose: el valor por
defecto ya es el bueno. Si el CDN de un sitio exige `Referer` (es el caso de
animelatinohd), no hay variable que lo cambie: lo manda el proveedor en
`EpisodeServer.headers`.

## Opción A — Docker Compose

Para probar el stack completo en local o en un VPS:

```bash
docker compose up -d --build
docker compose ps
curl localhost:8000/health
```

Qué levanta:

- `api`: la imagen de este repositorio, publicada en el puerto 8000.
- `redis`: `redis:7-alpine` sin persistencia (es caché, se puede perder).
- `byparr`: `ghcr.io/thephaseless/byparr:latest`, en el puerto 8191.

La API espera a que Redis responda a `PING` antes de arrancar. Byparr comparte la
IP de salida con la API, que es obligatorio: `cf_clearance` va atado a IP y
user-agent.

Para parar y borrar:

```bash
docker compose down
```

## Opción B — Coolify

Coolify puede construir el `Dockerfile` o desplegar el `docker-compose.yml`
completo. La segunda opción es la recomendada porque crea Redis y Byparr con la
red y los nombres que espera la API.

1. **Nuevo recurso → Docker Compose** y pega el contenido de
   `docker-compose.yml` (o apunta al repositorio si lo tienes en Git).
2. En *Environment Variables* no hace falta nada: el compose ya define
   `ANIREST_REDIS_URL` y `ANIREST_BYPARR_URL`. Añade solo lo que quieras cambiar
   (por ejemplo `ANIREST_HTTP_IMPERSONATE`).
3. En la configuración del servicio `api`, pon el puerto expuesto `8000` y el
   *Healthcheck Path* en `/health`.
4. Si despliegas solo el `Dockerfile`, crea antes un Redis y un Byparr aparte y
   pasa sus URLs como variables; el contenedor de la API no lleva Redis dentro.
5. Despliega y revisa los logs: debe aparecer el arranque de Uvicorn sin errores
   de importación.

El servidor puede ser ARM64: la imagen base y `nodejs` existen para `arm64` y
`amd64`, así que no hay que cambiar nada. Si el build falla por `nodejs`, revisa
que la imagen base siga siendo Bookworm o posterior (Node ≥ 18).

## Cloudflare Tunnel

Sirve para exponer la API por HTTPS sin abrir puertos. Seanime necesita una URL
alcanzable; el túnel se la da.

### Con token (recomendado)

1. En Cloudflare Zero Trust: *Networks → Tunnels → Create a tunnel*.
2. Elige *Cloudflared* y copia el token.
3. Instala `cloudflared` en el mismo host que la API y arranca con el token:

```bash
docker run -d --name cloudflared --restart unless-stopped --network host \
  cloudflare/cloudflared:latest tunnel --no-autoupdate run --token <TOKEN>
```

`--network host` es de Linux; en Docker Desktop quítalo y usa
`host.docker.internal` como servicio (paso 4).

4. En *Public Hostnames* añade `anirest.tudominio.com`. El servicio depende de
   dónde corra `cloudflared`:
   - En el host (binario o servicio del sistema): `http://localhost:8000`.
   - En un contenedor con `--network host` (Linux): `http://localhost:8000`.
   - En un contenedor sin red host (Docker Desktop): `http://host.docker.internal:8000`.
   - Dentro de la red del compose: `http://api:8000`.

### Con `config.yml`

```yaml
tunnel: <UUID>
credentials-file: /etc/cloudflared/<UUID>.json
ingress:
  - hostname: anirest.tudominio.com
    service: http://localhost:8000
  - service: http_status:404
```

El túnel solo afecta al tráfico de entrada: las peticiones que hace AniREST a
los sitios de anime salen por la IP del servidor, la misma que ve Byparr.

AniREST no tiene autenticación propia. Si el hostname va a quedar público, añade
una política de *Cloudflare Access* o un `WAF` que limite el acceso; si no, deja
el túnel apuntando a una URL que solo uses tú.

## Comprobaciones tras desplegar

```bash
curl https://anirest.tudominio.com/health
# {"status":"ok"}

curl https://anirest.tudominio.com/extractors
# debe listar "byse", "animelatinohd-bridge", "lulustream" y "ytdlp"
```

Si `/extractors` no lista `byse`, el despliegue no incluyó el extractor o no
tiene Node. Comprueba dentro del contenedor:

```bash
docker compose exec api node --version
docker compose exec api python -c "import app.extractors.byse"
```

Prueba una resolución real (sustituye el bridge por uno fresco):

```bash
curl "https://anirest.tudominio.com/stream?url=<bridge>&referer=https://www.animelatinohd.com/"
```

Debe responder `{"videoSources":[{"type":"m3u8",...}]}`. Si devuelve
`extractor_error`, el mensaje dice qué extractor falló y por qué.

## Problemas frecuentes

- **`Falta 'node' ...` al resolver Byse.** La imagen no tiene Node o
  `ANIREST_NODE_BINARY` apunta mal. Solo afecta a Byse; el resto sigue
  funcionando.
- **502 en `/episode-server` o `/stream`.** Mira el log: el resolver deja
  `Sin resolver <url>: <error>`. Un 403 del sitio suele ser un enlace caducado o
  un reto de Cloudflare sin Byparr.
- **El reto de Cloudflare no se resuelve.** `ANIREST_BYPARR_URL` debe apuntar a
  un Byparr vivo y con la misma IP de salida que la API.
- **El vídeo da 403 en el reproductor.** El CDN exige `Referer`; si Seanime no lo
  respeta, hace falta el proxy de vídeo (fase 7.5 del `PLAN.md`).
- **Caché vacía tras reiniciar.** Normal si Redis no está configurado: la caché
  en memoria vive en el proceso.

## Proxy de vídeo (hosts que exigen sesión)

Apagado por defecto. Para activarlo en `.env`:

```
ANIREST_PROXY_BASE_URL=http://192.168.1.136:8000   # URL que ve el servidor de Seanime
ANIREST_PROXY_SECRET=<cadena aleatoria larga>
ANIREST_PROXY_HOSTS=tnmr.org,streamtape.com          # o * para todos
```

`episode-server` sustituye entonces la `url` de esas fuentes por
`/stream/proxy?...`, un enlace firmado (HMAC) con caducidad (`ANIREST_PROXY_LINK_TTL`).
Si Seanime y AniREST corren en el mismo servidor, usa la IP de la LAN en
`PROXY_BASE_URL` para que el vídeo no pase por el túnel de Cloudflare.
