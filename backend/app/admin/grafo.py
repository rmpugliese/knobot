"""Il grafo della wiki, e una pagina della wiki letta dal cruscotto.

I nodi sono le pagine dell'indice gia' in memoria, piu' le voci della mappa
che nessuna pagina ha ancora riempito: queste si disegnano vuote, cosi' in
un'immagine sola si vede cosa la wiki ha e cosa la mappa prevede ancora.
Gli archi sono i rimandi `[[slug]]`: valgono solo verso una pagina che
esiste o verso una voce della mappa; un rimando verso il nulla non e' un arco.
"""
from __future__ import annotations

import re
from html import escape
from typing import Any

from markupsafe import Markup

from ..wiki.config import WikiConfig
from ..wiki.indice import Indice
from ..wiki.mapping import leggi_mappa
from ..wiki.page import WIKILINK, Page

PAGINA = "/admin/conoscenza/pagina/"


def _famiglia(wiki: WikiConfig, tipo: str) -> str:
    return wiki.family_name_of(tipo) or tipo or "senza tipo"


def dati(indice: Indice, wiki: WikiConfig) -> dict[str, Any]:
    nodi: dict[str, dict[str, Any]] = {
        slug: {"id": slug, "nome": p.nome, "tipo": p.tipo, "famiglia": _famiglia(wiki, p.tipo),
               "rimandi": 0, "mancante": False}
        for slug, p in indice.pagine.items()
    }
    for voce in leggi_mappa(wiki, set(wiki.types)):
        if voce.slug not in nodi:
            nodi[voce.slug] = {"id": voce.slug, "nome": voce.nome, "tipo": voce.tipo,
                               "famiglia": _famiglia(wiki, voce.tipo), "rimandi": 0, "mancante": True}
    archi: set[tuple[str, str]] = set()
    for slug, p in indice.pagine.items():
        for verso in p.wikilinks():
            if verso != slug and verso in nodi:
                archi.add((slug, verso))
    for da, a in archi:
        nodi[da]["rimandi"] += 1
        nodi[a]["rimandi"] += 1
    famiglie = sorted({n["famiglia"] for n in nodi.values()})
    return {
        "nodi": sorted(nodi.values(), key=lambda n: n["id"]),
        "archi": sorted([da, a] for da, a in archi),
        "famiglie": famiglie,
    }


def chi_cita(indice: Indice, slug: str) -> list[Page]:
    return sorted((p for p in indice.pagine.values() if p.slug != slug and slug in p.wikilinks()),
                  key=lambda p: p.nome.lower())


# ---------- il testo di una sezione, in HTML ----------

LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
GRASSETTO = re.compile(r"\*\*(.+?)\*\*")


def _in_linea(testo: str, esiste: dict[str, str]) -> str:
    """Escape prima, poi i soli tre segni che la wiki usa: link, rimandi, grassetto."""
    fuori = escape(testo, quote=False)

    def link(m: re.Match[str]) -> str:
        # Il testo e' gia' passato dall'escape: resta solo la virgoletta.
        return f'<a href="{m.group(2).replace(chr(34), "&quot;")}" rel="noopener" target="_blank">{m.group(1)}</a>'

    def rimando(m: re.Match[str]) -> str:
        slug = m.group(1)
        if slug in esiste:
            return f'<a href="{PAGINA}{slug}">{escape(esiste[slug], quote=False)}</a>'
        return f'<span class="rimando-mancante" title="non è ancora una pagina">{slug}</span>'

    fuori = LINK.sub(link, fuori)
    fuori = WIKILINK.sub(rimando, fuori)
    return GRASSETTO.sub(r"<strong>\1</strong>", fuori)


def in_html(corpo: str, esiste: dict[str, str]) -> Markup:
    """`esiste`: slug -> nome delle pagine scritte; un rimando si legge con il nome."""
    blocchi: list[str] = []
    elenco: list[str] = []
    paragrafo: list[str] = []

    def chiudi() -> None:
        if paragrafo:
            blocchi.append(f"<p>{_in_linea(' '.join(paragrafo), esiste)}</p>")
            paragrafo.clear()
        if elenco:
            blocchi.append("<ul>" + "".join(f"<li>{_in_linea(v, esiste)}</li>" for v in elenco) + "</ul>")
            elenco.clear()

    for riga in corpo.splitlines():
        r = riga.strip()
        if not r:
            chiudi()
        elif r.startswith(("- ", "* ")):
            if paragrafo:
                chiudi()
            elenco.append(r[2:])
        else:
            if elenco:
                chiudi()
            paragrafo.append(r)
    chiudi()
    return Markup("\n".join(blocchi))
