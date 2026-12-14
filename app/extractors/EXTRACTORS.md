# Extractores de vídeo

`app/extractors/` convierte la página de un reproductor (el embed que devuelve un
proveedor) en fuentes de vídeo reales: `.m3u8` o `.mp4`.

## Cómo se elige un extractor

- `BaseExtractor` declara `name`, `hosts` y `extract(url, referer)`. `hosts` acepta
  dominios (coincide también con subdominios) o `("explícito",)` y `("*",)` para un
  comodín. `default_timeout` es 20 s.
- El registro es automático: cualquier subclase con `name` se apunta en
  `EXTRACTORS` al importarse, y `discover()` importa todos los módulos del paquete.
  Un archivo nuevo basta.
- `StreamResolver.find` recorre primero los extractores concretos y deja el
  comodín (`ytdlp`) para el final, así que un host conocido nunca cae en yt-dlp.
- `StreamResolver.resolve_server` solo toca las fuentes con `type: "unknown"`.
  Las resuelve en paralelo y cambia cada embed por sus fuentes; si un extractor
  falla, se registra `Sin resolver <url>: <error>` y se mantiene el embed original.
  La respuesta nunca se queda sin lista por un extractor roto.

En `/episode-server` el orden es: proveedor → `resolve_server` → comprobación de
fuentes vivas (`probe.py`) → reescritura al proxy (si el host está configurado).
Todo ese bloque corre solo si los extractores están activos
(`ANIREST_EXTRACTORS_ENABLED`).

## Extractores

| Nombre | Hosts | Estrategia | Fixtures |
|---|---|---|---|
| `animelatinohd-bridge` | `website.animelatinohd.com` | Abre el bridge y sigue su `iframe` | `tests/fixtures/animelatinohd/bridge.html`, `bridge-byse.html` |
| `lulustream` | `lplaygo.com`, `luplaylu.com`, `lulustream.com` | Desempaqueta el script del reproductor | `tests/fixtures/lulustream/player.html` |
| `byse` | `byseraguci.com` | API del reproductor + proof-of-work + AES-256-GCM | `tests/fixtures/byse/` |
| `voe` | `voe.sx` y espejos conocidos | Redirección JS + JSON ofuscado | `tests/fixtures/voe/page.html` |
| `ytdlp` | `*` | yt-dlp como librería (último recurso) | — |

### `animelatinohd-bridge`

El `bridge_url` del proveedor no es un vídeo: es una página con un `iframe` hacia
el reproductor. El extractor la pide con `Referer` de `www.animelatinohd.com`
(por defecto), recorre hasta tres `iframe` y para cada uno:

1. Delega en cualquier extractor concreto registrado que reconozca ese host.
2. Si ninguno resuelve, pide el `iframe` y busca una URL de vídeo en su HTML.
3. Si el HTML parece VOE (aunque el dominio sea nuevo), usa el descifrado de
   `voe` sobre el contenido.

Si nada funciona, el error lista los hosts probados.

### `lulustream`

El `.m3u8` no está en claro: va dentro de un script empaquetado con el *packer* de
Dean Edwards (`eval(function(p,a,c,k,e,d){...})`). El extractor lo desempaqueta
(índice en base variable, hasta 62), busca `file:"..."` y, si no hay, la primera
URL `.m3u8`/`.mp4` del texto. Descarta los vídeos de muestra que el reproductor
lleva en el HTML antes de cargar el real (`bigbuckbunny`, `test-videos.co.uk`,
`/demo/`, etc.).

### `byse`

SPA sin vídeo en el HTML. Repite los pasos del navegador:

1. `GET https://byseraguci.com/api/videos/{code}/embed/details` → `embed_frame_url`.
2. `GET https://<frame>/api/videos/{code}/embed/settings` → ¿hay captcha?
3. `POST .../embed/captcha` → nonce, token y dificultad.
4. `POST .../embed/captcha/verify` con la solución → token.
5. `POST .../embed/playback` con `{"fingerprint": {}}` → payload cifrado.

Las peticiones llevan `X-Embed-Origin`, `X-Embed-Referer` y `X-Embed-Parent`; sin
ellas la API responde 403. El token del captcha va en `X-Captcha-Token`.

El proof-of-work lo resuelve `byse_pow.js` con Node (subproceso; presupuesto de
18 s, habitual 2-6 s) y el playback viene en AES-256-GCM: la clave son dos trozos
de `key_parts` elegidos por `version` (30 trozos en las capturas actuales).

`byse` declara `default_timeout = 35`, pero el resolver le pasa el timeout global
(`ANIREST_EXTRACTOR_TIMEOUT`, 20 s por defecto) como a todos. Con el PoW dentro del
presupuesto de 18 s, ese valor va justo; si un día falla por tiempo, súbelo antes
de tocar el código.

### `voe`

`yt-dlp` no trae extractor de VOE, así que se descifra a mano. La página `/e/<id>`
redirige por JavaScript a un dominio rotativo y publica un
`<script type="application/json">[...]</script>` ofuscado:

```
ROT13 → quitar separadores → base64 → desplazar -3 cada carácter → invertir → base64 → JSON
```

De ahí salen `source` (HLS) y `direct_access_url` (MP4). El extractor sigue hasta
tres redirecciones JS y descarta los vídeos de muestra. Como los dominios espejo
rotan, el bridge también reconoce VOE por el contenido de la página
(`looks_like_voe`), no solo por la lista de hosts.

### `ytdlp`

Comodín para cualquier host que yt-dlp entienda. Corre en un hilo
(`asyncio.to_thread`), sin descargar, y traduce la salida a `VideoSource`:
calidades por altura (`1080p`), subtítulos de `info["subtitles"]` y tipo
`m3u8`/`mp4`/`unknown` según protocolo y extensión. Si el entorno define
`SSL_CERT_FILE`, `CURL_CA_BUNDLE` o `REQUESTS_CA_BUNDLE`, pasa
`compat_opts: {"no-certifi"}` para no fallar con `CERTIFICATE_VERIFY_FAILED` detrás
de un proxy que re-firma TLS.

## Comprobar que una fuente sirve

Antes de responder, `episode-server` comprueba las fuentes cuando hay más de una:

- `.m3u8`: `GET` con `Range: bytes=0-2047` y se exige que empiece por `#EXTM3U`.
- Resto: `HEAD` y se exige código < 400.

Cada fuente tiene `ANIREST_SOURCE_PROBE_TIMEOUT` segundos (4 por defecto, `0`
desactiva). Las que fallan se descartan; si no sobrevive ninguna, se devuelven
todas, porque es mejor intentarlo que quedarse sin lista. La comprobación usa las
mismas cabeceras que la respuesta (`Referer` incluido).

## Depurar un embed

```bash
curl "localhost:8000/extractors"
curl "localhost:8000/stream?url=<embed>&referer=<referer>"
```

`/extractors` muestra nombre, hosts y timeout de los extractores cargados.
`/stream` resuelve un embed suelto con la misma caché que `/episode-server`
(10 min) y devuelve, además, `proxyUrls` cuando el proxy está activo. Si un CDN
responde 403 a la URL ya extraída, `scripts/probe_source.py "<url>"` prueba varios
`Referer` y dos clientes TLS para ver qué acepta.

## Añadir un extractor

```python
# app/extractors/mihost.py
from app.extractors.base import BaseExtractor
from app.schemas import VideoSource


class MiHostExtractor(BaseExtractor):
    name = "mihost"
    hosts = ("mihost.com",)

    async def extract(self, url: str, referer: str | None = None) -> list[VideoSource]:
        ...
```

No hay que registrar nada ni tocar `resolver.py`: el módulo se importa solo. Si el
extractor es un comodín, declara `hosts = ("*",)` y quedará detrás de todos los
concretos.
