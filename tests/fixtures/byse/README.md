# Fixtures de Byse

**Capturas reales del 2026-12-11** del reproductor `byseraguci.com`, el segundo
que animelatinohd usa en algunos servidores. Todas salen del mismo episodio
(`code = 5kwx8raufefr`, Overlord episodio 1).

| Archivo | Origen |
|---|---|
| `page.html` | `https://byseraguci.com/e/5kwx8raufefr` (SPA: no lleva el vídeo) |
| `details.json` | `GET https://byseraguci.com/api/videos/5kwx8raufefr/embed/details` |
| `settings.json` | `GET https://<frame>/api/videos/5kwx8raufefr/embed/settings` |
| `captcha.json` | `POST …/embed/captcha` con `{}` → nonce, dificultad y token |
| `verify.json` | `POST …/embed/captcha/verify` con la solución del proof-of-work |
| `playback.json` | `POST …/embed/playback` con `{"fingerprint":{}}` → payload cifrado |
| `sources.json` | JSON descifrado de `playback.json` (el `.m3u8`) |

## Detalles que importan

- El host del reproductor (`embed_frame_url`) rota: hoy `fpgvjbo5k8c8rd.org`.
- Las peticiones necesitan `X-Embed-Origin` (host del embedder), `X-Embed-Referer`
  (URL del bridge) y `X-Embed-Parent` (URL `/e/<code>`); sin ellas la API responde
  403 «embedding from this domain is not allowed for this video».
- `playback` exige un body con la clave `fingerprint` (aunque vaya vacía: con `{}`
  responde 405 «method not allowed»). El token del captcha va en `X-Captcha-Token`.
- El payload viene en AES-256-GCM con 30 trozos de clave; `version` decide cuáles
  dos se concatenan. `tests/test_byse_extractor.py` comprueba que `playback.json`
  descifra exactamente a `sources.json`.
