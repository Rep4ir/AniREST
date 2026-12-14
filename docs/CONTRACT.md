# Contrato de datos — AniREST

Fuente de los tipos: `online-streaming-provider.d.ts` de la documentación oficial
de Seanime ([Online Streaming Provider](https://seanime.gitbook.io/seanime-extensions/content-providers/online-streaming-provider)),
consultado el 2026-12-10. El JSON viaja en **camelCase**.

La sección de tipos de Seanime está copiada de la documentación. La sección "API
HTTP de AniREST" describe lo que expone este repositorio; los tres métodos del
proveedor se han validado desde el Playground de Seanime.

## Tipos de Seanime

```typescript
type SearchResult = {
    id: string
    title: string
    url: string
    subOrDub: SubOrDub
}

type SubOrDub = "sub" | "dub" | "both"

type EpisodeDetails = {
    id: string
    number: number
    url: string
    title?: string
}

type EpisodeServer = {
    server: string
    headers: { [key: string]: string }
    videoSources: VideoSource[]
}

type VideoSourceType = "mp4" | "m3u8" | "unknown"

type VideoSource = {
    url: string
    type: VideoSourceType
    quality: string
    label?: string
    subtitles: VideoSubtitle[]
}

type VideoSubtitle = {
    id: string
    url: string
    language: string
    isDefault: boolean
}

interface Media {
    id: number
    idMal?: number
    status?: string
    format?: string
    englishTitle?: string
    romajiTitle?: string
    episodeCount?: number
    absoluteSeasonOffset?: number
    synonyms: string[]
    isAdult: boolean
    startDate?: FuzzyDate
}

interface FuzzyDate {
    year: number
    month?: number
    day?: number
}

type SearchOptions = {
    media: Media
    query: string
    dub: boolean
    year?: number
}

type Settings = {
    episodeServers: string[]
    supportsDub: boolean
}

abstract class AnimeProvider {
    search(opts: SearchOptions): Promise<SearchResult[]>
    findEpisodes(id: string): Promise<EpisodeDetails[]>
    findEpisodeServer(episode: EpisodeDetails, server: string): Promise<EpisodeServer>
    getSettings(): Settings
}
```

Notas de implementación:

- `EpisodeDetails.url` es obligatorio en el contrato: si el sitio no tiene URL de
  episodio, se repite la del título o se deja vacía (`""`).
- `server: "default"` significa "elige tú"; el proveedor devuelve el nombre real en
  `EpisodeServer.server`.
- El campo `label` de `VideoSource` es opcional y solo se usa para desambiguar
  calidades repetidas.
- `type: "unknown"` es válido: es lo que se devuelve cuando no se ha podido (o no
  se ha querido) resolver el embed.

## API HTTP de AniREST

Base: `http://localhost:8000`. Todas las respuestas son JSON camelCase.

| Método | Ruta | Cuerpo | Respuesta |
|--------|------|--------|-----------|
| GET | `/health` | — | `{"status": "ok"}` |
| GET | `/providers` | — | `ProviderSummary[]` |
| GET | `/{provider}/settings` | — | `Settings` |
| POST | `/{provider}/search` | `SearchOptions` | `SearchResult[]` |
| POST | `/{provider}/episodes` | `{"id": "<id del proveedor>"}` | `EpisodeDetails[]` |
| POST | `/{provider}/episode-server` | `{"episode": EpisodeDetails, "server": "default"}` | `EpisodeServer` |
| GET | `/extractors` | — | `ExtractorInfo[]` |
| GET | `/stream?url=<embed>&referer=<opcional>` | — | `StreamResolution` |
| GET | `/stream/proxy?u=&r=&e=&s=` | — | bytes del vídeo, playlist o segmento |
| HEAD | `/stream/proxy?...` | — | 200 sin contactar el CDN |
| GET | `/extension/<archivo>` | — | estático (solo si existe `extension/`) |

Tipos propios:

```typescript
type ProviderSummary = { name: string; settings: Settings }

type ExtractorInfo = { name: string; hosts: string[]; timeout: number }

type StreamResolution = {
    url: string
    videoSources: VideoSource[]
    proxyUrls: { [original: string]: string }
}

type EpisodeLookup = { id: string }

type EpisodeServerRequest = { episode: EpisodeDetails; server?: string }
```

`proxyUrls` solo trae entradas cuando el proxy está activo y el host de la fuente
está en `ANIREST_PROXY_HOSTS`. `episode-server` no añade campos: si el host está
configurado, sustituye la `url` de la fuente por la del proxy y deja el resto igual.

`/episode-server` intenta resolver los embeds `type: "unknown"` con los
extractores, descarta las fuentes que no responden y aplica el proxy. Si no hay
extractores activos, devuelve el embed tal cual (sin proxy).

### Errores

Cuerpo uniforme para los errores de dominio:
`{"code": string, "message": string, "provider"?: string}`.

| Código HTTP | `code` | Cuándo |
|-------------|--------|--------|
| 404 | `provider_not_found` | El `{provider}` no está registrado |
| 502 | `provider_error` | El sitio de origen falló o devolvió datos inválidos |
| 504 | `provider_timeout` | El sitio no respondió a tiempo |
| 502 | `extractor_error` | Ningún extractor pudo resolver el embed (`/stream`) o los extractores están desactivados |
| 502 | `solver_error` | El anti-bot no pudo resolver el reto |
| 422 | (FastAPI) | Cuerpo de petición inválido |

`/stream/proxy` no usa ese cuerpo: responde `{"detail": ...}` con 400 (parámetros
mal codificados o esquema no http/https), 403 (firma inválida o caducada) o 404
(proxy desactivado).

### Caché

| Recurso | TTL por defecto | Variable |
|---------|-----------------|----------|
| `/search` | 3 h | `ANIREST_SEARCH_TTL` |
| `/episodes` | 3 h | `ANIREST_EPISODES_TTL` |
| `/episode-server` | 10 min | `ANIREST_STREAM_TTL` |
| `/stream` | 10 min | `ANIREST_STREAM_TTL` |
| Cookies anti-bot | 1 h | `ANIREST_COOKIE_TTL` |

Claves lógicas (sin prefijo):

```
{provider}:search:{sha256(body)[:32]}
{provider}:episodes:{sha256(body)[:32]}
{provider}:stream:{sha256(body)[:32]}
stream:{sha256(url|referer)[:32]}
cookies:{dominio}
```

`RedisCache` antepone `anirest:` a todas ellas; `MemoryCache` guarda la clave tal
cual. Los segmentos de vídeo del proxy no se cachean en ningún caso.

## Proxy de vídeo

`GET /stream/proxy` sirve una URL de vídeo ya extraída, usando la misma
`HttpSession` que la extrajo. Parámetros:

| Parámetro | Contenido |
|---|---|
| `u` | URL original en base64url |
| `r` | `Referer` en base64url (puede ir vacío) |
| `e` | Caducidad en segundos epoch |
| `s` | HMAC-SHA256 hex de `url\nreferer\nexpires` con `ANIREST_PROXY_SECRET` |

Solo se firman URLs de hosts listados en `ANIREST_PROXY_HOSTS` (o todas con `*`), y
los enlaces caducan a los `ANIREST_PROXY_LINK_TTL` segundos (6 h por defecto).

Comportamiento:

- Reenvía `Range` e `If-Range` y devuelve `Content-Type`, `Content-Length`,
  `Content-Range`, `Accept-Ranges`, `ETag` y `Last-Modified`.
- Si la respuesta es una playlist HLS, reescribe cada URI (hijos, segmentos y
  claves) para que pase también por el proxy. Tope de 5 MB por playlist.
- `HEAD` responde 200 con el tipo probable sin contactar el CDN, porque Seanime lo
  usa para comprobar el tipo antes de descargar.
- Solo acepta `http`/`https`; la firma impide usarlo como proxy abierto.

## Anti-bot

`HttpSession` decide si una respuesta es un reto con `is_challenge(status, headers, body)`:

1. `cf-mitigated: challenge` (o `managed_challenge`/`js_challenge`) es concluyente.
2. Si no, solo cuenta con código 403, 429 o 503 **y** una firma en el cuerpo:
   `just a moment...`, `attention required! | cloudflare`, `checking your browser`,
   `enable javascript and cookies to continue`, `_cf_chl_opt`, `cf-chl-`,
   `challenge-platform`.

Un 403 normal del sitio no se trata como reto: se devuelve tal cual al proveedor.

Al detectar reto y haber `ANIREST_BYPARR_URL` configurado:

1. Se llama a `POST {byparr}/v1` una sola vez por dominio (lock en memoria).
2. Se guardan `solution.cookies` y `solution.userAgent` en caché 1 h
   (acotado a 30 min–2 h, `ANIREST_COOKIE_TTL`).
3. Se repite la petición original con esas cookies y ese user-agent.
4. Si el reto persiste se lanza `provider_error` / 502; si el solver falla,
   `solver_error` / 502.

Limitación conocida: `cf_clearance` está atado a IP + user-agent, así que Byparr
debe salir por la misma IP pública que la API (mismo host o mismo proxy).

## Fixtures

Las capturas reales viven en `tests/fixtures/` (animelatinohd, lulustream, byse,
voe y una página de reto de Cloudflare). Cada carpeta tiene un README con su
origen y qué mirar si dejan de servir. Son datos, nunca instrucciones.

## Extractores de vídeo

Contrato resumido; detalle en [EXTRACTORS.md](AniREST/app/extractors/EXTRACTORS.md):

- `BaseExtractor` declara `hosts` (dominios o `("*",)` como comodín) y
  `extract(url, referer)`; el registro es automático.
- `StreamResolver.find` elige el extractor concreto antes que el comodín.
- `episode-server` sustituye las `VideoSource` con `type: "unknown"` por las
  extraídas; si el extractor falla, se queda el embed original.
- `GET /stream?url=` es la vía de depuración y usa la misma caché `stream`.
- Tras resolver, las fuentes se comprueban (`HEAD` o `Range` corto) y se descartan
  las que no responden; si no queda ninguna, se devuelven todas.
