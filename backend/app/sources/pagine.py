"""Le sorgenti da un sito che non e' WordPress: una sitemap, o un elenco di
indirizzi pagina per pagina.

Stessa pulizia degli articoli (`to_markdown` con i `noise_selectors`), stessa
provenienza: l'indirizzo della pagina e' l'indirizzo citato. Non si seguono
i link: entrano solo le pagine della sitemap o dell'elenco.

Un sito altrui si tratta con rispetto: si legge `robots.txt`, una pagina
alla volta con una pausa, e un'intestazione che dice cosa siamo, senza dati
di nessuno. Una pagina gia' importata con la stessa data della sitemap non
si riscarica.
"""
from __future__ import annotations

import hashlib
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from .config import SourcesConfig
from .convert import to_markdown, word_count
from .store import Report, Source, SourceStore, clean_title
from .wordpress import SourceProtocolError, SourceTimeout, SourceUnavailable

AGENTE = "knobot-importatore/1.0 (legge le pagine pubbliche per un assistente)"
# Le sorgenti delle pagine stanno in un intervallo di id loro: sopra i
# documenti PDF, che stanno sopra WordPress.
BASE_ID = 2 * 10 ** 12
MASSIMO_PAGINE = 5000
_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class Lettore:
    """Le richieste al sito, una alla volta."""

    def __init__(self, config: SourcesConfig, client: httpx.Client | None = None,
                 dormi: Callable[[float], None] = time.sleep) -> None:
        self.config = config
        self._client = client or httpx.Client(timeout=30.0, follow_redirects=True,
                                              headers={"User-Agent": AGENTE})
        self._dormi = dormi
        self._ultima = 0.0
        self._robots: dict[str, RobotFileParser] = {}

    def close(self) -> None:
        self._client.close()

    def get(self, url: str) -> httpx.Response:
        attesa = self.config.pausa - (time.monotonic() - self._ultima)
        if self._ultima and attesa > 0:
            self._dormi(attesa)
        try:
            return self._client.get(url, headers={"User-Agent": AGENTE})
        except httpx.TimeoutException as exc:
            raise SourceTimeout(f"{url} non ha risposto entro il tempo massimo") from exc
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"{url} non raggiungibile: {exc}") from exc
        finally:
            self._ultima = time.monotonic()

    def permesso(self, url: str) -> bool:
        """Se `robots.txt` del sito lascia leggere questa pagina. Senza
        `robots.txt`, o se non risponde, si legge."""
        a = urlparse(url)
        radice = f"{a.scheme}://{a.netloc}"
        if radice not in self._robots:
            regole = RobotFileParser()
            try:
                r = self.get(radice + "/robots.txt")
                regole.parse(r.text.splitlines() if r.status_code == 200 else [])
            except (SourceTimeout, SourceUnavailable):
                regole.parse([])
            self._robots[radice] = regole
        return self._robots[radice].can_fetch(AGENTE, url)

    def sitemap(self, url: str, profondita: int = 0) -> list[tuple[str, str]]:
        """(indirizzo, lastmod) di ogni pagina. Un indice di sitemap si segue,
        fino a due livelli."""
        r = self.get(url)
        if r.status_code >= 400:
            raise SourceProtocolError(f"la sitemap {url} risponde {r.status_code}")
        try:
            radice = ET.fromstring(r.content)
        except ET.ParseError as exc:
            raise SourceProtocolError(f"{url} non è una sitemap XML: {exc}") from exc
        if not radice.tag.endswith(("sitemapindex", "urlset")):
            raise SourceProtocolError(f"{url} non è una sitemap XML: comincia con <{radice.tag}>")
        fuori: list[tuple[str, str]] = []
        if radice.tag.endswith("sitemapindex"):
            if profondita >= 2:
                return fuori
            for figlia in radice.iter(f"{_NS}sitemap"):
                loc = (figlia.findtext(f"{_NS}loc") or "").strip()
                if loc:
                    fuori += self.sitemap(urljoin(url, loc), profondita + 1)
                if len(fuori) >= MASSIMO_PAGINE:
                    break
            return fuori[:MASSIMO_PAGINE]
        for voce in radice.iter(f"{_NS}url"):
            loc = (voce.findtext(f"{_NS}loc") or "").strip()
            if loc:
                fuori.append((urljoin(url, loc), (voce.findtext(f"{_NS}lastmod") or "").strip()[:10]))
        return fuori[:MASSIMO_PAGINE]


def elenco(config: SourcesConfig, lettore: Lettore,
           esclusi: list[str] | None = None) -> list[tuple[str, str]]:
    """Le pagine da importare, con la data se la sitemap la dice. Quelle nei
    percorsi da escludere restano fuori, e finiscono in `esclusi`."""
    if config.origine == "sitemap":
        if not config.sitemap:
            raise SourceProtocolError("manca l'indirizzo della sitemap in sources.json")
        voci = lettore.sitemap(config.sitemap)
    elif config.origine == "elenco":
        voci = [(u, "") for u in config.indirizzi]
    else:
        raise SourceProtocolError(f"origine «{config.origine}»: qui solo sitemap o elenco")
    visti: set[str] = set()
    fuori = []
    for url, data in voci:
        if url in visti:
            continue
        visti.add(url)
        if config.escluso(url):
            if esclusi is not None:
                esclusi.append(url)
            continue
        fuori.append((url, data))
    return fuori


def id_della_pagina(url: str) -> int:
    return BASE_ID + int(hashlib.sha1(url.encode()).hexdigest()[:12], 16) % 10 ** 12


def _slug(url: str) -> str:
    parti = [p for p in urlparse(url).path.split("/") if p]
    ultimo = parti[-1] if parti else "home"
    return ultimo.rsplit(".", 1)[0] if ultimo.endswith((".html", ".htm", ".php")) else ultimo


def _data(intestazione: str) -> str:
    try:
        return parsedate_to_datetime(intestazione).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return ""


def costruisci(url: str, html: str, data: str, config: SourcesConfig) -> Source | None:
    """Una sorgente da una pagina HTML, o None se non ha testo."""
    from bs4 import BeautifulSoup

    zuppa = BeautifulSoup(html or "", "html.parser")
    h1 = zuppa.find("h1")
    titolo = clean_title(h1.get_text(" ") if h1 else (zuppa.title.get_text(" ") if zuppa.title else ""))
    corpo_html = zuppa.find("main") or zuppa.find("article") or zuppa.body or zuppa
    corpo = to_markdown(str(corpo_html), config.noise_selectors)
    if not corpo.strip():
        return None
    # Il titolo e' gia' nell'intestazione: un h1 ripetuto in cima al corpo e' rumore.
    if titolo and corpo.startswith(f"## {titolo}"):
        corpo = corpo[len(f"## {titolo}"):].lstrip()
    slug = _slug(url)
    return Source(
        id=id_della_pagina(url),
        tipo="pagina",
        slug=slug,
        url=url,
        titolo=titolo or slug.replace("-", " ").capitalize(),
        pubblicato=data,
        modificato=data,
        categorie=[],
        natura=config.natura_della_pagina(urlparse(url).path, titolo),
        parole=word_count(corpo),
        corpo=corpo,
        nota_revisione=config.review_notes.get(slug, ""),
    )


def sync_pagine(config: SourcesConfig, store: SourceStore, lettore: Lettore, *,
                prune: bool = False, dry_run: bool = False, oggi: str = "") -> Report:
    report = Report()
    oggi = oggi or time.strftime("%Y-%m-%d")
    gia: dict[str, dict[str, Any]] = {str(d.get("url")): d for _, d in store.all_frontmatter()}
    voci = elenco(config, lettore)
    vivi: set[int] = set()
    for url, data in voci:
        slug = _slug(url)
        if config.is_other_language(url):
            continue
        if slug in config.exclude_slugs:
            report.saltati.append((slug, "escluso dalla configurazione"))
            continue
        vivi.add(id_della_pagina(url))
        prima = gia.get(url)
        if prima and data and str(prima.get("modificato", "")) == data:
            report.invariati.append(slug)        # la sitemap dice che non e' cambiata
            continue
        if not lettore.permesso(url):
            report.saltati.append((slug, "robots.txt non lo permette"))
            continue
        try:
            r = lettore.get(url)
        except (SourceTimeout, SourceUnavailable) as exc:
            report.saltati.append((slug, str(exc)))
            continue
        if r.status_code >= 400:
            report.saltati.append((slug, f"risponde {r.status_code}"))
            continue
        if "html" not in r.headers.get("content-type", "text/html"):
            report.saltati.append((slug, f"non è una pagina HTML ({r.headers.get('content-type')})"))
            continue
        source = costruisci(url, r.text, data or _data(r.headers.get("last-modified", "")) or oggi, config)
        if source is None:
            report.saltati.append((slug, "nessun contenuto testuale"))
            continue
        stato = store.write(source, dry_run=dry_run)
        getattr(report, {"aggiunto": "aggiunti", "aggiornato": "aggiornati", "invariato": "invariati"}[stato]).append(slug)
    if prune:
        report.rimossi = store.prune(vivi, dry_run=dry_run)
    store.write_index(dry_run=dry_run)
    if not dry_run:
        stato = store.load_state()
        stato["last_sync"] = store.now()
        stato["documenti"] = len(store.files())
        store.save_state(stato)
    return report
