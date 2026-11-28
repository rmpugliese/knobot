"""Lettura della REST API di WordPress.

Si usa l'API invece di raschiare l'HTML perche' i contenuti arrivano gia'
strutturati e con la data di modifica: e' cio' che rende possibile
l'incrementale, e quindi una storia in git leggibile invece di 266 file
riscritti a ogni giro.
"""
from __future__ import annotations

from html import unescape
from typing import Any

import httpx

FIELDS = "id,slug,link,title,content,date,modified_gmt,type,categories"


class SourceError(RuntimeError):
    code = "source_error"


class SourceUnavailable(SourceError):
    code = "source_unavailable"


class SourceTimeout(SourceError):
    code = "source_timeout"


class SourceProtocolError(SourceError):
    code = "source_protocol"


class WordPressClient:
    def __init__(self, site: str, client: httpx.Client | None = None, timeout: float = 90.0) -> None:
        self.site = site.rstrip("/")
        self._client = client or httpx.Client(
            timeout=timeout, headers={"User-Agent": "knobot-sources/0.1"}
        )

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, params: dict[str, Any]) -> httpx.Response:
        try:
            response = self._client.get(f"{self.site}/wp-json/wp/v2/{path}", params=params)
        except httpx.TimeoutException as exc:
            raise SourceTimeout(f"{self.site} non ha risposto entro il tempo massimo: {exc}") from exc
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"{self.site} non raggiungibile: {exc}") from exc
        return response

    def categories(self) -> dict[int, str]:
        names: dict[int, str] = {}
        page = 1
        while True:
            response = self._get("categories", {"per_page": 100, "page": page, "_fields": "id,name"})
            if response.status_code == 400:
                break
            if response.status_code >= 400:
                raise SourceProtocolError(f"categorie: risposta {response.status_code}")
            batch = response.json()
            if not batch:
                break
            # I nomi arrivano con le entita' HTML: senza risolverle,
            # "Speranza&amp;Coraggio" non corrisponde a nessuna voce della mappa.
            names.update({item["id"]: unescape(item["name"]) for item in batch})
            if page >= int(response.headers.get("x-wp-totalpages", page)):
                break
            page += 1
        return names

    def fetch(self, wp_type: str, since: str | None = None) -> list[dict[str, Any]]:
        """Scarica i contenuti pubblicati, eventualmente solo quelli modificati
        dopo `since` (ISO 8601 senza fuso, come lo vuole WordPress)."""
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            params: dict[str, Any] = {
                "per_page": 100,
                "page": page,
                "orderby": "modified",
                "order": "asc",
                "status": "publish",
                "_fields": FIELDS,
            }
            if since:
                params["modified_after"] = since

            response = self._get(wp_type, params)
            if response.status_code == 400:
                # Oltre l'ultima pagina WordPress risponde 400: non e' un errore.
                break
            if response.status_code >= 400:
                raise SourceProtocolError(
                    f"{wp_type}: risposta {response.status_code} da {self.site}"
                )

            try:
                batch = response.json()
            except ValueError as exc:
                raise SourceProtocolError(f"{wp_type}: risposta non interpretabile") from exc

            if not batch:
                break
            items.extend(batch)
            if page >= int(response.headers.get("x-wp-totalpages", page)):
                break
            page += 1
        return items
