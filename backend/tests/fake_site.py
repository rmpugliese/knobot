"""Un sito WordPress finto, servito in memoria.

I test non devono toccare il sito in linea: girerebbero solo con la rete e
cambierebbero esito ogni volta che viene pubblicato un articolo.
"""
from __future__ import annotations

from typing import Any

import httpx

CATEGORIE = {1: "Informazioni", 2: "Ricerca", 3: "Storie di glioblastoma", 4: "Speranza&amp;Coraggio"}


def documento(
    id: int,
    slug: str,
    *,
    tipo: str = "post",
    titolo: str = "Titolo",
    contenuto: str = "<p>Testo dell'articolo, abbastanza lungo da non essere vuoto.</p>",
    categorie: list[int] | None = None,
    modificato: str = "2026-01-01T10:00:00",
    link: str | None = None,
) -> dict[str, Any]:
    return {
        "id": id,
        "slug": slug,
        "type": tipo,
        "link": link or f"https://sito.test/{slug}/",
        "title": {"rendered": titolo},
        "content": {"rendered": contenuto},
        "date": "2025-01-01T10:00:00",
        "modified_gmt": modificato,
        "categories": categorie or [],
    }


def transport(posts: list[dict], pages: list[dict] | None = None) -> httpx.MockTransport:
    pages = pages or []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params)

        if path.endswith("/categories"):
            if int(params.get("page", 1)) > 1:
                return httpx.Response(400, json=[])
            body = [{"id": i, "name": n} for i, n in CATEGORIE.items()]
            return httpx.Response(200, json=body, headers={"x-wp-totalpages": "1"})

        items = posts if path.endswith("/posts") else pages if path.endswith("/pages") else None
        if items is None:
            return httpx.Response(404, json={})

        since = params.get("modified_after")
        if since:
            items = [i for i in items if i["modified_gmt"] > since]

        if int(params.get("page", 1)) > 1:
            return httpx.Response(400, json=[])
        return httpx.Response(200, json=items, headers={"x-wp-totalpages": "1"})

    return httpx.MockTransport(handler)
