"""Le sorgenti dal cruscotto: `sources.json` in un modulo, e la prova del sito.

Le parti tecniche (`output_dir`, `noise_selectors`, `review_notes`) restano
nel file e non si toccano. Le mappe si scrivono una voce per riga, come
`chiave: valore`; i commenti «//» che stanno dentro una mappa si tengono.
"""
from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path
from typing import Any

import httpx

from ..sources.config import NATURE_PRIORITY
from ..sources.wordpress import SourceError, WordPressClient
from .il_pack import NonSalvato, cambia
from .prompt import _normalizza

NATURE = tuple(NATURE_PRIORITY)
ORIGINI = ("wordpress", "sitemap", "elenco")
SITO = re.compile(r"https?://[^/\s]+(/[^\s]*)?")
FILE = "sources.json"


def _righe(testo: str) -> list[str]:
    return [r.strip() for r in _normalizza(testo).split("\n") if r.strip()]


def _mappa_in_testo(mappa: dict[str, str]) -> str:
    return "\n".join(f"{k}: {v}" for k, v in (mappa or {}).items() if not str(k).startswith("//"))


def leggi(pack: Path) -> dict[str, Any]:
    raw = json.loads((pack / FILE).read_text(encoding="utf-8"))
    return {
        "site": str(raw.get("site", "")),
        "types": _mappa_in_testo(raw.get("types") or {}),
        "default_nature": str(raw.get("default_nature", "divulgativo")),
        "nature_by_type": _mappa_in_testo(raw.get("nature_by_type") or {}),
        "nature_by_category": _mappa_in_testo(raw.get("nature_by_category") or {}),
        "nature_by_title": _mappa_in_testo(raw.get("nature_by_title") or {}),
        "exclude_slugs": "\n".join(raw.get("exclude_slugs") or []),
        "other_language_markers": "\n".join(raw.get("other_language_markers") or []),
        "origine": str(raw.get("origine", "wordpress")),
        "sitemap": str(raw.get("sitemap", "")),
        "indirizzi": "\n".join(raw.get("indirizzi") or []),
        "escludi_percorsi": "\n".join(raw.get("escludi_percorsi") or []),
        "nature_by_path": _mappa_in_testo(raw.get("nature_by_path") or {}),
    }


def _mappa(testo: str, cosa: str, problemi: list[str], nature: bool = True) -> dict[str, str]:
    """`chiave: valore`, una per riga. Si taglia all'ultimo «:», perche' un
    nome di categoria o un'espressione possono contenerne uno."""
    fuori: dict[str, str] = {}
    for riga in _righe(testo):
        chiave, due_punti, valore = riga.rpartition(":")
        chiave, valore = chiave.strip(), valore.strip()
        if not due_punti or not chiave or not valore:
            problemi.append(f"{cosa}: «{riga}» si scrive come chiave: valore")
            continue
        if nature and valore not in NATURE:
            problemi.append(f"{cosa}: «{valore}» non è una natura (sono {', '.join(NATURE)})")
            continue
        fuori[chiave] = valore
    return fuori


def _con_i_commenti(vecchia: Any, nuova: dict[str, str]) -> dict[str, str]:
    commenti = {k: v for k, v in (vecchia or {}).items() if str(k).startswith("//")}
    return {**commenti, **nuova}


def salva(pack: Path, campi: dict[str, str]) -> None:
    problemi: list[str] = []
    sito = campi.get("site", "").strip().rstrip("/")
    if not SITO.fullmatch(sito):
        problemi.append("il sito si scrive con il protocollo, come https://www.sito.it")
    origine = campi.get("origine", "wordpress").strip() or "wordpress"
    if origine not in ORIGINI:
        problemi.append(f"l'origine è una fra {', '.join(ORIGINI)}")
    tipi = _mappa(campi.get("types", ""), "tipi di contenuto", problemi, nature=False)
    if origine == "wordpress" and not tipi:
        problemi.append("tipi di contenuto: almeno uno, come posts: articolo")
    sitemap = campi.get("sitemap", "").strip()
    if origine == "sitemap" and not SITO.fullmatch(sitemap):
        problemi.append("la sitemap si scrive intera, come https://www.sito.it/sitemap.xml")
    indirizzi = _righe(campi.get("indirizzi", ""))
    if origine == "elenco" and not indirizzi:
        problemi.append("l'elenco vuole almeno un indirizzo, uno per riga")
    for u in indirizzi:
        if not SITO.fullmatch(u):
            problemi.append(f"«{u}» non è un indirizzo intero, come https://www.sito.it/pagina/")
    escludi = _righe(campi.get("escludi_percorsi", ""))
    for e in escludi:
        if "://" in e or " " in e:
            problemi.append(f"«{e}» non è un percorso: si scrive come /tag/, senza il sito")
    per_percorso = _mappa(campi.get("nature_by_path", ""), "natura per percorso", problemi)
    for espressione in per_percorso:
        try:
            re.compile(espressione)
        except re.error as exc:
            problemi.append(f"natura per percorso: «{espressione}» non è un'espressione valida ({exc})")
    per_tipo = _mappa(campi.get("nature_by_type", ""), "natura per tipo", problemi)
    per_categoria = _mappa(campi.get("nature_by_category", ""), "natura per categoria", problemi)
    per_titolo = _mappa(campi.get("nature_by_title", ""), "natura per titolo", problemi)
    for espressione in per_titolo:
        try:
            re.compile(espressione)
        except re.error as exc:
            problemi.append(f"natura per titolo: «{espressione}» non è un'espressione valida ({exc})")
    for tipo in per_tipo if tipi else ():
        if tipo not in tipi:
            problemi.append(f"natura per tipo: «{tipo}» non è fra i tipi di contenuto")
    predefinita = campi.get("default_nature", "").strip()
    if predefinita not in NATURE:
        problemi.append(f"la natura di partenza è una fra {', '.join(NATURE)}")
    if problemi:
        raise NonSalvato(problemi)

    def applica(raw: dict[str, Any]) -> None:
        raw["site"] = sito
        # Un pack WordPress di prima resta com'era: le chiavi nuove si
        # scrivono solo quando servono.
        if origine != "wordpress" or "origine" in raw:
            raw["origine"] = origine
        for chiave, valore in (("sitemap", sitemap), ("indirizzi", indirizzi), ("escludi_percorsi", escludi)):
            if valore:
                raw[chiave] = valore
            else:
                raw.pop(chiave, None)
        if per_percorso or raw.get("nature_by_path"):
            raw["nature_by_path"] = _con_i_commenti(raw.get("nature_by_path"), per_percorso)
        if tipi:
            raw["types"] = _con_i_commenti(raw.get("types"), tipi)
        raw["default_nature"] = predefinita
        raw["nature_by_type"] = _con_i_commenti(raw.get("nature_by_type"), per_tipo)
        raw["nature_by_category"] = _con_i_commenti(raw.get("nature_by_category"), per_categoria)
        raw["nature_by_title"] = _con_i_commenti(raw.get("nature_by_title"), per_titolo)
        raw["exclude_slugs"] = _righe(campi.get("exclude_slugs", ""))
        raw["other_language_markers"] = _righe(campi.get("other_language_markers", ""))
    cambia(pack, applica, FILE)


# ---------- la prova del sito ----------

def _totale(client: WordPressClient, tipo: str) -> int | None:
    r = client._get(tipo, {"per_page": 1, "_fields": "id"})
    if r.status_code >= 400:
        return None
    try:
        return int(r.headers.get("x-wp-total", ""))
    except ValueError:
        return len(r.json()) if isinstance(r.json(), list) else None


def prova(sito: str, tipi: list[str], http: httpx.Client | None = None) -> dict[str, Any]:
    """Il sito risponde come un WordPress? Quanti contenuti per tipo, e quali
    categorie con quanti articoli. Non scrive niente."""
    sito = sito.strip().rstrip("/")
    if not SITO.fullmatch(sito):
        return {"errore": "Il sito si scrive con il protocollo, come https://www.sito.it."}
    client = WordPressClient(sito, client=http, timeout=20.0)
    try:
        radice = client._get("types", {})
        try:
            ok = radice.status_code < 400 and isinstance(radice.json(), dict)
        except ValueError:
            ok = False
        if not ok:
            return {"errore": f"{sito} risponde, ma non come un sito WordPress: /wp-json/wp/v2 non c'è "
                              f"o è chiuso (risposta {radice.status_code}). L'importazione funziona solo "
                              "con WordPress e la sua API pubblica."}
        totali = {t: _totale(client, t) for t in tipi}
        categorie: list[tuple[str, int]] = []
        pagina = 1
        while True:
            r = client._get("categories", {"per_page": 100, "page": pagina, "_fields": "name,count"})
            if r.status_code >= 400:
                break
            try:
                lotto = r.json()
            except ValueError:
                break
            if not lotto:
                break
            categorie += [(unescape(c["name"]), int(c.get("count", 0))) for c in lotto]
            if pagina >= int(r.headers.get("x-wp-totalpages", pagina)):
                break
            pagina += 1
    except SourceError as exc:
        return {"errore": str(exc)}
    finally:
        if http is None:
            client.close()
    categorie.sort(key=lambda c: -c[1])
    return {"sito": sito, "totali": totali, "categorie": categorie}


def _percorsi(esclusi: list[str]) -> list[tuple[str, int]]:
    """Le pagine contate per il primo pezzo del percorso, come /tag/."""
    from collections import Counter
    from urllib.parse import urlsplit
    conti = Counter("/" + (urlsplit(u).path.strip("/").split("/")[0] + "/" if urlsplit(u).path.strip("/") else "")
                    for u in esclusi)
    return conti.most_common(12)


def prova_pagine(pack: Path, campi: dict[str, str], http: httpx.Client | None = None) -> dict[str, Any]:
    """La prova di un sito che non e' WordPress, con cio' che e' scritto nel
    modulo: quante pagine nella sitemap o nell'elenco, e la prima che si
    puo' leggere, scaricata e pulita. Non scrive niente."""
    from ..sources.config import SourcesConfig
    from ..sources.pagine import Lettore, costruisci, elenco

    raw = json.loads((pack / FILE).read_text(encoding="utf-8"))
    problemi: list[str] = []
    config = SourcesConfig(
        site=campi.get("site", "").strip().rstrip("/"), output_dir=pack,
        origine=campi.get("origine", ""), sitemap=campi.get("sitemap", "").strip(),
        indirizzi=tuple(_righe(campi.get("indirizzi", ""))),
        escludi_percorsi=tuple(_righe(campi.get("escludi_percorsi", ""))),
        nature_by_path=_mappa(campi.get("nature_by_path", ""), "", problemi),
        nature_by_title=_mappa(campi.get("nature_by_title", ""), "", problemi),
        default_nature=campi.get("default_nature", "divulgativo") or "divulgativo",
        other_language_markers=tuple(_righe(campi.get("other_language_markers", ""))),
        noise_selectors=tuple(raw.get("noise_selectors") or ()), pausa=0.5,
    )
    lettore = Lettore(config, client=http) if http is not None else Lettore(config)
    try:
        esclusi: list[str] = []
        voci = elenco(config, lettore, esclusi)
        if not voci:
            if esclusi:
                return {"errore": f"Tutte le {len(esclusi)} pagine sono nei percorsi da escludere."}
            return {"errore": "La sitemap non elenca nessuna pagina." if config.origine == "sitemap"
                    else "L'elenco è vuoto."}
        saltate: list[str] = []
        for url, data in voci[:5]:
            if config.is_other_language(url):
                continue
            if not lettore.permesso(url):
                saltate.append(f"{url}: robots.txt non lo permette")
                continue
            r = lettore.get(url)
            if r.status_code >= 400:
                saltate.append(f"{url}: risponde {r.status_code}")
                continue
            esempio = costruisci(url, r.text, data, config)
            if esempio is None:
                saltate.append(f"{url}: nessun contenuto testuale")
                continue
            return {"origine": config.origine, "pagine": len(voci), "saltate": saltate,
                    "percorsi": _percorsi([u for u, _ in voci]),
                    "esclusi": len(esclusi), "percorsi_esclusi": _percorsi(esclusi),
                    "esempio": {"url": url, "titolo": esempio.titolo, "natura": esempio.natura,
                                "parole": esempio.parole, "testo": esempio.corpo[:1200]}}
        return {"errore": "Nessuna delle prime pagine si legge: " + "; ".join(saltate)}
    except SourceError as exc:
        return {"errore": str(exc)}
    finally:
        if http is None:
            lettore.close()

