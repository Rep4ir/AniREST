# Extensión de Seanime para AniREST

Una extensión `onlinestream-provider` que no hace scraping: traduce las cuatro
llamadas de Seanime a peticiones HTTP contra AniREST y devuelve el JSON tal cual.

```
Provider.search()          -> POST {base}/{provider}/search
Provider.findEpisodes()    -> POST {base}/{provider}/episodes
Provider.findEpisodeServer() -> POST {base}/{provider}/episode-server
Provider.getSettings()     -> incrustado al generar el manifiesto
```

## Generar el manifiesto

Con la API arrancada, para que el generador copie `getSettings()` del proveedor:

```bash
python docs/seanime-extension/build_manifest.py animelatinohd \
  --base-url http://192.168.1.136:8000
```

Escribe `docs/seanime-extension/dist/anirest-animelatinohd.json`. Si la API no
está levantada, los ajustes se pueden pasar a mano:

```bash
python docs/seanime-extension/build_manifest.py animelatinohd \
  --base-url http://192.168.1.136:8000 --servers SUB,LAT --dub
```

Opciones: `--manifest-uri` (URL pública del JSON, necesaria para instalar),
`--id`, `--name`, `--lang` (por defecto `es`), `--timeout` (para leer los ajustes
de la API) y `--out` (ruta del JSON).

## Instalar en Seanime

Seanime no lee archivos locales. Su cuadro *Add extensions* pide una URL, descarga
el JSON y, al pulsar *Install*, reenvía al servidor el campo `manifestURI` del propio
JSON (`handleInstall → InstallExternalExtension(manifestURI)` en
`internal/extension_repo/external.go`). Si ese campo va vacío, el alta revienta con:

```
Error: failed to fetch extension data, failed to fetch extension manifest,
Get "": unsupported protocol scheme ""
```

1. Genera el manifiesto con dos URLs: `--base-url` es la API de AniREST y
   `--manifest-uri` es dónde vas a servir este JSON.

   ```bash
   python docs/seanime-extension/build_manifest.py animelatinohd \
     --base-url http://192.168.1.136:8000 \
     --manifest-uri http://192.168.1.136:8099/anirest-animelatinohd.json
   ```

   El generador rechaza una `--manifest-uri` que no empiece por `http://` o
   `https://`, y avisa si la omites.

2. Sirve la carpeta generada mientras instalas (el puerto debe ser alcanzable
   desde Seanime; no uses `localhost` si Seanime corre en otro equipo):

   ```bash
   python -m http.server 8099 --directory docs/seanime-extension/dist
   ```

3. En Seanime: *Extensions* → *Add extensions* → pega la URL del JSON → *Find* →
   *Install*.

4. Para el `http.server`: el JSON ya está copiado en la carpeta de extensiones.
   Solo hace falta levantarlo otra vez si regeneras el manifiesto o si quieres que
   el chequeo de actualizaciones de Seanime no falle (va a esa misma URL).

La URL de la API queda incrustada en el `payload`: si cambia, regenera el manifiesto
(no hay ajustes editables dentro de la extensión).

## Probar antes de instalar (Playground)

El generador deja dos archivos: el `.json` que se instala y un `.ts` gemelo con
el mismo código sin escapes de JSON. **En el Playground se pega el `.ts`**, nunca
el valor de `payload` copiado del JSON.

1. Elige tipo `onlinestream-provider` y lenguaje **TypeScript** (el código lleva
   anotaciones de tipo; con JavaScript no compila).
2. Pega el contenido completo de `dist/anirest-animelatinohd.ts`.
3. Comprueba el final: la última línea tiene que ser `}` (el cierre de la clase
   `Provider`). El generador imprime `payload: N líneas, M caracteres, termina
   en '}'`; si lo pegado no acaba igual, el texto se cortó.

El error `typescript compilation errors: [Unterminated string literal]` significa
que el código llegó **cortado** a mitad de una cadena: esbuild (el compilador que
usa Seanime, `JSVMTypescriptToJS` en `internal/extension_repo/goja.go`) solo da ese
mensaje cuando el fichero acaba dentro de unas comillas. Con el payload completo
de este repositorio compila sin errores.

## Si el reproductor no muestra imagen

Síntoma en la consola del navegador: `HLS error ... manifestParsingError` y
`no EXTM3U delimiter`. Significa que el reproductor recibió el HTML del embed en vez
de un `.m3u8`: AniREST no resolvió la fuente (o el manifiesto es antiguo).

1. `curl "<base-url>/extractors"`: deben salir `animelatinohd-bridge` y `lulustream`.
   Si solo aparece `ytdlp`, el servidor corre una versión anterior: reinícialo o
   vuelve a desplegar.
2. `curl "<base-url>/stream?url=<embed>&referer=https://www.animelatinohd.com/"`:
   debe devolver `type: "m3u8"`. Si devuelve 502, mira el log del servidor: cada
   fallo de extractor deja un aviso `Sin resolver ...`.
3. Regenera el manifiesto si cambió `provider.ts`: el JSON guarda el payload dentro,
   así que hay que reinstalar la extensión tras cada cambio.

El payload actual hace de red de seguridad: si `/episode-server` devuelve fuentes
`type: "unknown"`, pide `/stream` para cada una (con el `Referer` del servidor) y se
queda con la primera que resuelva.

## Qué comprobar en el Playground (tarea 2.4)

- `search` devuelve resultados y el `id` que se manda a `findEpisodes` es el mismo.
- `findEpisodeServer` llega a AniREST y este responde en menos de 35 s (el timeout
  del `fetch` de Seanime es 35 s; la extensión corta a los 25 s).
- El `body` se manda como texto JSON con `Content-Type: application/json`, que es
  lo que hace el resto de extensiones. El runtime de Seanime acepta `string` tal
  cual y objetos como JSON (`internal/goja/goja_bindings/fetch.go`), así que no hay
  doble codificación ni 422 por el cuerpo.

**Aviso:** hoy `/episode-server` devuelve `bridge_url`s con `type: "unknown"`, no
vídeos. La reproducción no funcionará hasta que la fase 7 (extractores) resuelva
esos enlaces; esta extensión sirve para validar la cadena completa antes de eso.

## Archivos

| Archivo | Para qué |
|---------|----------|
| `provider.ts` | Plantilla del proveedor; los huecos los rellena el generador |
| `build_manifest.py` | Genera el JSON instalable |
| `dist/` | Salida generada (ignorada por git) |

## Instalación sin `http.server` (v1.1.0)

El repositorio incluye `extension/anirest-animelatinohd.json` ya generado
(`SUB, LAT, CAST`, base `http://192.168.1.136:8000`) y AniREST lo sirve en
`/extension/anirest-animelatinohd.json`. En Seanime: *Extensions* → *Add extensions* →
`http://192.168.1.136:8000/extension/anirest-animelatinohd.json` → *Find* → *Install*.
Si Seanime no puede alcanzar esa IP, regenera con otra `--base-url`/`--manifest-uri`.
Alternativa sin red: copia el `.json` a la carpeta `extensions` del directorio de datos
de Seanime y reinicia Seanime.
