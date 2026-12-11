# Fixtures de LuluStream

**Captura real del 2026-12-11** de `https://lplaygo.com/e/eadd2mufsn33`, que
redirige a `https://luplaylu.com/e/eadd2mufsn33` (82 KB). Es el reproductor al que
apunta el `iframe` del bridge de animelatinohd.

| Archivo | Página | Tamaño |
|---|---|---|
| `player.html` | `https://luplaylu.com/e/eadd2mufsn33` (vía `lplaygo.com`) | ~81 KB |

## Qué mirar si deja de servir

- El `.m3u8` no está en el HTML en claro: va dentro de un script empaquetado con el
  *packer* de Dean Edwards,
  `eval(function(p,a,c,k,e,d){...}('<payload>',<base>,<count>,'<palabras>'.split('|')))`.
  `app/extractors/animelatinohd.py` lo desempaqueta (base 62) y busca `file:"..."`.
- La URL del `.m3u8` lleva firma (`?t=...&s=...&e=...`) y caduca (~8 h), así que la
  fixture sirve para probar el parseo, no para reproducir.
- El reproductor tiene detección de devtools y un `aff 8405`; no afecta al parseo.
- El CDN de la URL firmada exige `Referer` (con `https://www.animelatinohd.com/`
  devuelve 200 y `#EXTM3U`). Una petición sin `Referer` responde 403 y quema la
  firma: hay que sacar una nueva del reproductor.
