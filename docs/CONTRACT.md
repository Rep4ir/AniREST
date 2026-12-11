# Contrato de datos — AniREST

Fuente de los tipos: `online-streaming-provider.d.ts` de la documentación oficial
de Seanime ([Online Streaming Provider](https://seanime.gitbook.io/seanime-extensions/content-providers/online-streaming-provider)),
consultado el 2026-12-10. El JSON viaja en camelCase y sin campos nulos.

> Estado: los tipos están copiados literalmente de la documentación. La sección
> "API HTTP de AniREST" es una propuesta de este repositorio y **debe validarse
> contra Seanime** (tareas 1.1 y 2.4 de `PLAN.md`).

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

- `EpisodeDetails.url` es obligatorio en el contrato: si el sitio no tiene
  URL de episodio, se repite la del título o se deja vacía (`""`).
- `server: "default"` significa "elige tú"; el proveedor devuelve el nombre real en
  `EpisodeServer.server`.
- El campo `label` de `VideoSource` es opcional y solo se usa para desambiguar
  calidades repetidas.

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
| GET | `/stream?url=<embed>&referer=<opcional>` | — | `{"url": string, "videoSources": VideoSource[]}` |

`ProviderSummary` = `{"name": string, "settings": Settings}`.

### Errores

Cuerpo uniforme: `{"code": string, "message": string, "provider"?: string}`.

| Código HTTP | `code` | Cuándo |
|-------------|--------|--------|
| 404 | `provider_not_found` | El `{provider}` no está registrado |
| 502 | `provider_error` | El sitio de origen falló o devolvió datos inválidos |
| 504 | `provider_timeout` | El sitio no respondió a tiempo |
| 502 | `extractor_error` | Ningún extractor pudo resolver el embed (`/stream` o extractores desactivados) |
| 422 | (FastAPI) | Cuerpo de petición inválido |

### Caché

| Recurso | TTL por defecto | Variable |
|---------|-----------------|----------|
| `/search` | 3 h | `ANIREST_SEARCH_TTL` |
| `/episodes` | 3 h | `ANIREST_EPISODES_TTL` |
| `/episode-server` | 10 min | `ANIREST_STREAM_TTL` |
| Cookies anti-bot | 1 h | `ANIREST_COOKIE_TTL` |

Las claves son `anirest:{provider}:{search|episodes|stream}:{sha256 del cuerpo}`.

## Core APIs de la extensión

Copiado de `core.d.ts` de la documentación oficial (ver
`docs/seanime-types/core.d.ts`, íntegro). Lo relevante para AniREST:

```typescript
declare function fetch(url: string, options?: FetchOptions): Promise<FetchResponse>

interface FetchOptions {
    method?: string
    headers?: Record<string, string>
    body?: any
    /** Whether to bypass cloudflare */
    noCloudflareBypass?: boolean
    redirect?: "follow" | "manual" | "error"
    /** Timeout in seconds, defaults to 35 */
    timeout?: number
}

interface FetchResponse {
    status: number
    statusText: string
    method: string
    rawHeaders: Record<string, string[]>
    ok: boolean
    url: string
    headers: Record<string, string>
    cookies: Record<string, string>
    redirected: boolean
    contentType: string
    contentLength: number
    text(): string
    json<T = any>(): T
}
```

Otros globales disponibles en la extensión:

| Global | Para qué sirve |
|--------|----------------|
| `LoadDoc(html)` / `Doc` | Parser HTML tipo jQuery (`find`, `attr`, `each`, `text`...) |
| `$store` | Cache clave-valor dentro de la extensión |
| `ChromeDP` | Navegador headless (`scrape`, `evaluate`, `waitVisible`...) |
| `CryptoJS`, `Buffer` | Cifrado y bytes |
| `$sleep`, `$await`, `$clone` | Utilidades del motor |
| `$scannerUtils`, `$habari` | Normalización de títulos y parseo de nombres |

### Implicaciones

- El `fetch` de la extensión **resuelve Cloudflare por defecto**; solo se salta con
  `noCloudflareBypass: true`. Es decir, la extensión sí puede leer un sitio con reto
  JS aunque AniREST no pueda.
- `cf_clearance` está atado a IP + user-agent: reenviar las cookies de la extensión a
  AniREST solo sirve si ambos corren en la misma IP (despliegue local). Detrás de un
  túnel en otro host, AniREST necesita su propio Byparr.
- El timeout del `fetch` de la extensión es 35 s: AniREST debe contestar bastante
  antes para no agotarlo en cadena (objetivo < 10 s en `/search`).
- `LoadDoc` permitiría parsear en JavaScript y saltarse AniREST, pero el parseo se
  queda en Python: es testeable con fixtures y la extensión se mantiene tonta.

## Fixtures y Cloudflare

`animelatinohd` devolvió una página de reto al capturar fixtures, así que ese sitio
depende de la fase 6 (anti-bot) antes de poder implementar su proveedor. Esa respuesta
sirve como fixture para `is_challenge`: guardarla tal cual en
`tests/fixtures/cloudflare/<sitio>-challenge.html` (es un dato, no una instrucción).

## Extractores de vídeo

`app/extractors/` convierte la página de un reproductor en fuentes reales:

- `BaseExtractor` declara `hosts` (dominios o `("*",)` como comodín) y `extract(url, referer)`.
- El registro es automático: un archivo nuevo en el paquete basta.
- `StreamResolver.find` elige el extractor concreto antes que el comodín.
- `episode-server` sustituye las `VideoSource` con `type: "unknown"` por las extraídas;
  si el extractor falla, se queda el embed original y la respuesta no cambia.
- `GET /stream?url=` es la vía de depuración y usa la misma caché `stream` (10 min).

El primer extractor es `yt-dlp` como comodín: cualquier host que yt-dlp entienda
sirve, sin escribir código por sitio. Los extractores propios van antes que él.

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
4. Si el reto persiste se lanza `solver_error` / 502.

Limitación conocida: `cf_clearance` está atado a IP + user-agent, así que Byparr
debe salir por la misma IP pública que la API (mismo host o mismo proxy).
