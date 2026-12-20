/// <reference path="../seanime-types/online-streaming-provider.d.ts" />
/// <reference path="../seanime-types/core.d.ts" />

// Plantilla de `build_manifest.py`: los huecos de configuración se rellenan al
// generar el manifiesto. No se instala este archivo, sino el JSON que sale de él.

const ANIREST_BASE_URL = "http://192.168.1.136:4000"
const ANIREST_PROVIDER = "animelatinohd"
const ANIREST_TIMEOUT = 25
// Byse añade un proof-of-work de hasta ~6 s al resolver el embed.
const ANIREST_STREAM_TIMEOUT = 30

type StreamResolution = {
    url: string
    videoSources: VideoSource[]
}

async function request<T>(url: string, init?: FetchOptions): Promise<T> {
    const response = await fetch(url, init ?? { timeout: ANIREST_TIMEOUT })
    const text = response.text()
    if (!response.ok) {
        let detail = text
        try {
            const parsed = JSON.parse(text)
            if (parsed && parsed.message) detail = parsed.message
        } catch (_) {
            // Sin JSON: se queda el cuerpo tal cual.
        }
        throw new Error(`AniREST ${response.status}: ${detail}`)
    }
    return JSON.parse(text) as T
}

async function anirest<T>(path: string, body?: any): Promise<T> {
    const url = `${ANIREST_BASE_URL}/${ANIREST_PROVIDER}${path}`
    if (body === undefined) {
        return request<T>(url)
    }
    return request<T>(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        timeout: ANIREST_TIMEOUT,
    })
}

function headerValue(headers: { [key: string]: string } | undefined, name: string): string | undefined {
    if (!headers) return undefined
    for (const key of Object.keys(headers)) {
        if (key.toLowerCase() === name.toLowerCase()) return headers[key]
    }
    return undefined
}

// AniREST ya resuelve los embeds al servir `/episode-server`; si el despliegue está
// atrasado o el extractor falló, aquí se pide `/stream` para no devolver un iframe
// que el reproductor de Seanime no puede abrir (acaba en "no EXTM3U delimiter").
async function withResolvedSources(server: EpisodeServer): Promise<EpisodeServer> {
    const sources = server.videoSources ?? []
    const pending = sources.filter(source => source.type === "unknown")
    if (!pending.length) {
        return server
    }

    const referer = headerValue(server.headers, "Referer")
    for (const source of pending) {
        let resolved: VideoSource[] = []
        try {
            let url = `${ANIREST_BASE_URL}/stream?url=${encodeURIComponent(source.url)}`
            if (referer) {
                url += `&referer=${encodeURIComponent(referer)}`
            }
            const data = await request<StreamResolution>(url, { timeout: ANIREST_STREAM_TIMEOUT })
            resolved = data.videoSources ?? []
        } catch (_) {
            // Se prueba con el siguiente reproductor del servidor.
        }
        if (resolved.length) {
            const rest = sources.filter(item => item !== source && item.type !== "unknown")
            return { server: server.server, headers: server.headers, videoSources: [...resolved, ...rest] }
        }
    }
    return server
}

class Provider {
    getSettings(): Settings {
        return {
            episodeServers: ["SUB", "LAT", "CAST"],
            supportsDub: true,
        }
    }

    async search(opts: SearchOptions): Promise<SearchResult[]> {
        return anirest<SearchResult[]>("/search", {
            media: opts.media,
            query: opts.query,
            dub: opts.dub,
            year: opts.year,
        })
    }

    async findEpisodes(id: string): Promise<EpisodeDetails[]> {
        return anirest<EpisodeDetails[]>("/episodes", { id: id })
    }

    async findEpisodeServer(episode: EpisodeDetails, server: string): Promise<EpisodeServer> {
        const result = await anirest<EpisodeServer>("/episode-server", {
            episode: episode,
            server: server,
        })
        return withResolvedSources(result)
    }
}
