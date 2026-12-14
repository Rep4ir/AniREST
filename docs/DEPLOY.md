# Despliegue de AniREST

AniREST es un contenedor sin estado: proveedores, extractores y proxy corren
dentro de la API, y Redis y Byparr son servicios aparte. La imagen es
multi-arquitectura (x86_64 y ARM64) porque la base es Debian Bookworm y Node se
instala desde `apt`.

Archivos implicados:

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Imagen de la API (Python 3.12 + Node 18, usuario sin privilegios, healthcheck). |
| `docker-compose.yml` | Stack local o de VPS: `api` + `redis` + `byparr`. |
| `.dockerignore` | Deja fuera tests, docs y `.env` de la imagen. |
| `scripts/probe_source.py` | Diagnóstico de un CDN que responde 403. |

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
| `ANIREST_EXTRACTORS_ENABLED` | `true` | `false` deja los embeds sin resolver y desactiva también el proxy. |
| `ANIREST_EXTRACTOR_TIMEOUT` | `20` | Timeout por extractor; el resolver añade 5 s. Byse hereda este valor y su PoW puede ir justo: súbelo si falla por tiempo. |
| `ANIREST_SOURCE_PROBE_TIMEOUT` | `4` | Segundos por fuente al comprobar que responde en `/episode-server`. `0` desactiva la comprobación. |
| `ANIREST_NODE_BINARY` | `node` | Ruta a Node si no está en el `PATH` o se llama distinto. |
| `ANIREST_BYPARR_TIMEOUT` | `60` | Lo que puede tardar Byparr en resolver un reto. |
| `ANIREST_COOKIE_TTL` | `3600` | Vida de las cookies `cf_clearance` (30 min–2 h). |
| `ANIREST_PROXY_BASE_URL` | vacío | URL pública/local del proxy. Vacío = proxy apagado. |
| `ANIREST_PROXY_SECRET` | vacío | Secreto HMAC de los enlaces del proxy. Obligatorio para activarlo. |
| `ANIREST_PROXY_HOSTS` | vacío | Hosts que se reescriben (separados por comas) o `*` para todos. |
| `ANIREST_PROXY_REFERER` | vacío | Fuerza el `Referer` hacia el CDN; si está vacío se usa el de `EpisodeServer.headers`. |
| `ANIREST_PROXY_LINK_TTL` | `21600` | Caducidad de los enlaces firmados (6 h). |

No hace falta definir `ANIREST_EXTRACTOR_TIMEOUT` en compose: el valor por defecto
ya es el bueno. Si el CDN de un sitio exige `Referer` (es el caso de
animelatinohd), el proveedor lo manda en `EpisodeServer.headers`.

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

La imagen copia solo `app/`, así que **no incluye `extension/`**: el JSON de la
extensión no se sirve desde `/extension` dentro del contenedor. Sírvelo aparte
(por ejemplo con `python -m http.server` desde el checkout) o añade el `COPY` que
falte en el `Dockerfile` si lo quieres dentro.

## Opción B — Coolify

Coolify puede construir el `Dockerfile` o desplegar el `docker-compose.yml`
completo. La segunda opción es la recomendada porque crea Redis y Byparr con la
red y los nombres que espera la API.

1. **Nuevo recurso → Docker Compose** y pega el contenido de
   `docker-compose.yml` (o apunta al repositorio si lo tienes en Git).
2. En *Environment Variables* no hace falta nada: el compose ya define
   `ANIREST_REDIS_URL` y `ANIREST_BYPARR_URL`. Añade solo lo que quieras cambiar
   (por ejemplo `ANIREST_HTTP_IMPERSONATE`) y las variables del proxy si lo usas.
3. En la configuración del servicio `api`, pon el puerto expuesto `8000` y el
   *Healthcheck Path* en `/health`.
4. Si despliegas solo el `Dockerfile`, crea antes un Redis y un Byparr aparte y
   pasa sus URLs como variables; el contenedor de la API no lleva Redis dentro.
5. Despliega y revisa los logs: debe aparecer el arranque de Uvicorn sin errores
   de importación.

El servidor puede ser ARM64: la imagen base y `nodejs` existen para `arm64` y
`amd64`, así que no hay que cambiar nada. Si el build falla por `nodejs`, revisa
que la imagen base siga siendo Bookworm o posterior (Node ≥ 18).

## Opción C — Proceso directo

Útil en una máquina donde no quieres contenedores:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Redis y Byparr se arrancan aparte y se apuntan con `ANIREST_REDIS_URL` y
`ANIREST_BYPARR_URL`. Necesita `node` >= 18 para el extractor de Byse. Si el
servicio tiene que arrancar solo, envuélvelo en una unidad de systemd que lance el
`uvicorn` del entorno virtual con las variables del `.env`.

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

El túnel solo afecta al tráfico de entrada: las peticiones que hace AniREST a los
sitios de anime salen por la IP del servidor, la misma que ve Byparr.

AniREST no tiene autenticación propia. Si el hostname va a quedar público, añade
una política de *Cloudflare Access* o un `WAF` que limite el acceso; si no, deja el
túnel apuntando a una URL que solo uses tú.

## Proxy de vídeo

Los CDN de vídeo firman la URL y, en la práctica, la atan al cliente o a la sesión
que hizo la extracción. La misma URL pedida desde Seanime (otro cliente, otro TLS)
devuelve 403. El proxy hace la petición desde la `HttpSession` que extrajo el
vídeo, así que conserva cookies, IP de salida y user-agent.

Apagado por defecto. Para activarlo, en `.env`:

```
ANIREST_PROXY_BASE_URL=http://127.0.0.1:8000   # URL que ve el servidor de Seanime
ANIREST_PROXY_SECRET=<cadena aleatoria larga>
ANIREST_PROXY_HOSTS=tnmr.org,r66nv9ed.com      # o * para todos
```

- Si Seanime y AniREST están en la misma máquina, usa `127.0.0.1` o la IP de LAN
  para que el vídeo no pase por el túnel de Cloudflare.
- `ANIREST_PROXY_HOSTS` admite dominios sueltos (también subdominios) o `*`.
  Empieza por los hosts concretos: `*` manda por tu servidor todo el vídeo.
- Los enlaces van firmados con HMAC y caducan (`ANIREST_PROXY_LINK_TTL`), así que
  no es un proxy abierto.
- Si el CDN exige un `Referer` distinto del que manda el proveedor, fíjalo con
  `ANIREST_PROXY_REFERER`.
- `episode-server` cambia la `url` de las fuentes afectadas por la del proxy; no
  añade campos al contrato. Con los extractores desactivados no se aplica.

## Comprobaciones tras desplegar

```bash
curl https://anirest.tudominio.com/health
# {"status":"ok"}

curl https://anirest.tudominio.com/extractors
# debe listar "byse", "animelatinohd-bridge", "lulustream", "voe" y "ytdlp"
```

Si `/extractors` no lista `byse`, el despliegue no incluyó el extractor o no tiene
Node. Comprueba dentro del contenedor:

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

Si un CDN da 403 con una URL ya extraída, ejecuta el diagnóstico en el servidor:

```bash
python scripts/probe_source.py "<url>"
```

Prueba varios `Referer` y dos clientes TLS (navegador y simple) e imprime el estado
de cada combinación. Si todas fallan, el token está atado a la sesión o ha
caducado: la salida buena es el proxy.

## Problemas frecuentes

- **`Falta 'node' ...` al resolver Byse.** La imagen no tiene Node o
  `ANIREST_NODE_BINARY` apunta mal. Solo afecta a Byse; el resto sigue
  funcionando.
- **502 en `/episode-server` o `/stream`.** Mira el log: el resolver deja
  `Sin resolver <url>: <error>`. Un 403 del sitio suele ser un enlace caducado o un
  reto de Cloudflare sin Byparr.
- **El reto de Cloudflare no se resuelve.** `ANIREST_BYPARR_URL` debe apuntar a un
  Byparr vivo y con la misma IP de salida que la API.
- **El vídeo da 403 en el reproductor.** Falta el proxy o su host no está en
  `ANIREST_PROXY_HOSTS`. La URL de Seanime debe ser `/stream/proxy?...`, no la del
  CDN.
- **`/extension/...` da 404.** La imagen Docker no copia `extension/`; sirve el
  JSON desde el checkout o añade el `COPY` al `Dockerfile`.
- **Caché vacía tras reiniciar.** Normal si Redis no está configurado: la caché en
  memoria vive en el proceso.
