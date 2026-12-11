# Fixtures de animelatinohd

**Capturas reales del 2026-12-10 y 2026-12-11**, tomadas de `https://www.animelatinohd.com`
desde un navegador que resolvió el reto de Cloudflare. El HTML está tal cual lo
sirve el sitio (incluido el *flight stream* de Next.js).

| Archivo | Página | Tamaño |
|---|---|---|
| `search.html` | `https://www.animelatinohd.com/directorio?search=naruto` | ~74 KB |
| `anime.html` | `https://www.animelatinohd.com/anime/naruto-shippuden` (500 episodios) | ~168 KB |
| `episode.html` | `https://www.animelatinohd.com/ver/the-last-naruto-the-movie/1` | ~65 KB |
| `bridge.html` | `https://website.animelatinohd.com/v/the-last-naruto-the-movie-episodio-1/<token>` (2026-12-11) | ~2 KB |

## Cómo se obtuvieron

El sitio devuelve un reto de Cloudflare a cualquier cliente HTTP sin navegador,
así que se capturaron abriendo cada página en un navegador real y guardando el
HTML servido. Si hay que refrescarlas, cualquier método que pase el reto sirve
(navegador, o `scripts/capture_fixture.py` con Byparr accesible).

## Qué mirar si dejan de servir

- Los datos ya no están en `__NEXT_DATA__` (formato viejo del sitio) sino en el
  *flight stream*: `self.__next_f.push([1, "<json>"])`. La clave útil es `data`.
  - `search.html` → `data` es una lista de títulos (`slug`, `name`, `poster`).
  - `anime.html` → `data = {anime, episodes, relations}`.
  - `episode.html` → `data = {anime, episode, players, next, prev, episodes}`.
- Si `data` desaparece o cambia de forma, el proveedor falla con
  `El stream de Next.js no contiene 'data'` en vez de devolver resultados vacíos.
- Los reproductores llevan `bridge_url` hacia `website.animelatinohd.com`, que
  responde 403 si no se envían `Referer` de `www.animelatinohd.com` (o una cookie
  `cf_clearance` válida si se pide desde fuera de un navegador).
- `bridge.html` es solo un envoltorio: un `<iframe>` hacia el reproductor
  (`lplaygo.com/e/<id>`, que redirige a `luplaylu.com`). El token de la URL caduca;
  si el bridge responde 403 con `El enlace ha expirado.`, hay que pedir uno nuevo
  desde la página del episodio.
