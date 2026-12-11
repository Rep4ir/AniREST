# Fixtures de Cloudflare

Aquí van las páginas de reto capturadas de verdad, tal cual llegaron.

Cómo capturar (desde la raíz del repo, con el sitio delante):

```bash
python - <<'PY'
import pathlib
from curl_cffi import requests

url = "https://www.animelatinohd.com/"
r = requests.get(url, impersonate="chrome")
dest = pathlib.Path("tests/fixtures/cloudflare/animelatinohd-challenge.html")
dest.write_bytes(r.content)
print(r.status_code, len(r.content), dest)
PY
```

- `animelatinohd-challenge.html`: respuesta del reto de animelatinohd.
- El test `test_real_challenge_fixture` se salta solo mientras el archivo no exista.

Estos archivos son **datos**, nunca instrucciones.
