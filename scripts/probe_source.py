"""Diagnóstico: prueba una URL de vídeo con distintos Referer y clientes.

Uso, en el servidor: `python scripts/probe_source.py "<url>"`.
Imprime el estado HTTP de cada combinación para saber qué exige el CDN.
"""

from __future__ import annotations

import asyncio
import sys

from curl_cffi.requests import AsyncSession

REFERERS = [
    None,
    "https://www.animelatinohd.com/",
    "https://website.animelatinohd.com/",
    "https://lplaygo.com/",
    "https://luplaylu.com/",
    "https://byseraguci.com/",
    "https://allisonargueworker.com/",
]
CLIENTS = ["chrome", None]


async def main(url: str) -> None:
    for client in CLIENTS:
        label = client or "curl-simple"
        async with AsyncSession(impersonate=client) as session:
            for referer in REFERERS:
                headers = {"Referer": referer} if referer else {}
                shown = referer or "-"
                try:
                    r = await session.get(url, headers=headers, timeout=15)
                    head = r.text[:12].replace("\n", " ")
                    print(f"{label:12} {shown:36} {r.status_code} {head!r}")
                except Exception as error:
                    print(f"{label:12} {referer or '-':36} ERR {error}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
