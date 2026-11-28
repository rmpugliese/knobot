"""Verifica meccanica delle pagine.

Nessun giudizio di un modello: sono controlli deterministici. È il motivo per
cui esistono — una pagina distillata la scrive un LLM, e l'unica difesa che non
dipende da lui è una regola che si può eseguire.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from ..sources.config import SourcesConfig
from ..sources.store import SourceStore
from .collegamenti import LINK, prosa
from .config import WikiConfig
from .page import Page
from .store import WikiStore

ERRORE = "errore"
AVVISO = "avviso"


@dataclass(frozen=True)
class Finding:
    livello: str
    pagina: str
    messaggio: str

    def __str__(self) -> str:
        return f"[{self.livello}] {self.pagina}: {self.messaggio}"


class Checker:
    def __init__(self, wiki: WikiConfig, sources: SourcesConfig) -> None:
        self.wiki = wiki
        self.store = WikiStore(wiki)
        self.sources = sources
        self.source_store = SourceStore(sources.output_dir)
        self._natura_per_slug: dict[str, str] | None = None
        self._percorsi: set[str] | None = None
        self._documenti: dict[tuple[str, str], int] | None = None

    # ---------- sorgenti ----------

    @property
    def natura_per_slug(self) -> dict[str, str]:
        if self._natura_per_slug is None:
            self._natura_per_slug = {
                path.stem: str(dati.get("natura", ""))
                for path, dati in self.source_store.all_frontmatter()
            }
        return self._natura_per_slug

    @property
    def percorsi(self) -> set[str]:
        """I percorsi degli indirizzi veri delle sorgenti, senza le barre ai
        lati. Si leggono dall'indirizzo di ogni sorgente, non si ricavano
        dallo slug: un sito mette lo slug subito dopo il dominio, un altro
        prima ci mette la data (/2024/12/25/slug/)."""
        if self._percorsi is None:
            self._percorsi = {
                urlparse(str(dati.get("url", ""))).path.strip("/")
                for _, dati in self.source_store.all_frontmatter()
                if dati.get("url")
            } | set(self.natura_per_slug)
        return self._percorsi

    @property
    def documenti(self) -> dict[tuple[str, str], int]:
        """(dominio, percorso) di ogni documento PDF -> quante pagine ha.
        Le sorgenti di un documento sono i suoi capitoli: la pagina piu' alta
        fra le loro e' l'ultima del documento."""
        if self._documenti is None:
            fuori: dict[tuple[str, str], int] = {}
            for _, dati in self.source_store.all_frontmatter():
                if dati.get("tipo") != "documento" or not dati.get("url"):
                    continue
                a = urlparse(str(dati["url"]))
                chiave = (a.netloc.lower().removeprefix("www."), a.path)
                try:
                    ultima = int(str(dati.get("pagine", "")).split("-")[-1])
                except ValueError:
                    ultima = 0
                fuori[chiave] = max(fuori.get(chiave, 0), ultima)
            self._documenti = fuori
        return self._documenti

    def _documento(self, analisi) -> str | None:
        """Per un collegamento a un documento: None se va bene, altrimenti
        cosa non va. Per un collegamento che non e' a un documento: «»."""
        chiave = (analisi.netloc.lower().removeprefix("www."), analisi.path)
        if chiave not in self.documenti:
            return ""
        pagina = re.fullmatch(r"page=(\d+)", analisi.fragment or "")
        if analisi.fragment and not pagina:
            return f"un documento si cita con #page=N, non #{analisi.fragment}"
        if pagina and not 1 <= int(pagina.group(1)) <= self.documenti[chiave]:
            return f"la pagina {pagina.group(1)} non c'è: il documento ne ha {self.documenti[chiave]}"
        return None

    def _site_host(self) -> str:
        return urlparse(self.sources.site).netloc.lower().removeprefix("www.")

    # ---------- controlli ----------

    def check_page(self, page: Page, slugs_esistenti: set[str]) -> list[Finding]:
        trovati: list[Finding] = []
        nome = page.slug

        def errore(msg: str) -> None:
            trovati.append(Finding(ERRORE, nome, msg))

        def avviso(msg: str) -> None:
            trovati.append(Finding(AVVISO, nome, msg))

        if not page.tipo:
            errore("manca il tipo nell'intestazione")
            return trovati

        famiglia = self.wiki.family_of(page.tipo)
        if famiglia is None:
            errore(f"tipo sconosciuto: {page.tipo}")
            return trovati

        if not page.aggiornata:
            avviso("manca la data di aggiornamento")

        # --- sezioni ---
        presenti = {t.lower() for t in page.titoli_sezioni}
        for richiesta in famiglia.required_sections:
            if richiesta.lower() not in presenti:
                errore(f"manca la sezione obbligatoria «{richiesta}»")
        for titolo in page.titoli_sezioni:
            if titolo.lower() not in {s.lower() for s in famiglia.known_sections}:
                avviso(f"sezione non prevista dallo schema: «{titolo}»")

        # --- citazioni nelle sezioni di contenuto ---
        # Una famiglia puo' dichiarare che le sue pagine citano una volta
        # sola. Vale per i numeri bimestrali: ogni notizia viene dallo stesso
        # numero, e ripetere quaranta volte lo stesso indirizzo non aggiunge
        # niente. Non vale in generale — una pagina di argomento con una fonte
        # sola oggi ne avra' cinque domani, e allora sapere quale affermazione
        # viene da dove e' tutto — quindi e' un elenco in configurazione e non
        # una regola sul numero di fonti.
        approfondire = page.section("Per approfondire")
        fonte_unica = (
            famiglia.cita_una_volta
            and len(page.fonti) == 1
            and bool(approfondire and approfondire.links())
        )
        for titolo in famiglia.content_sections:
            sezione = page.section(titolo)
            if sezione is None or sezione.vuota:
                continue
            if not sezione.links() and not fonte_unica:
                errore(f"la sezione «{titolo}» non cita alcuna fonte")

        # --- i collegamenti portano davvero da qualche parte ---
        # Si guardano tutte le sezioni, «Per approfondire» compresa, e con una
        # lettura permissiva: il regex dei collegamenti pretende uno schema
        # valido, quindi un «httpshttps://» non lo vede nemmeno. E' cosi' che
        # 88 link rotti hanno attraversato la prima distillazione senza che
        # nessun controllo li notasse.
        host = self._site_host()
        # Una famiglia puo' dichiarare dei domini esterni ammessi. Per i
        # notiziari sono gli editori scientifici: la notizia e' lo studio, e
        # mandare chi legge all'articolo di commento invece che al lavoro
        # originale toglie proprio la traccia che la mission chiede. L'elenco
        # e' chiuso — fra i collegamenti di quei numeri ci sono anche
        # google.com e una piattaforma di raccolta fondi.
        fidati = set(famiglia.fonte_esterna_ammessa)
        for sezione in page.sezioni:
            for match in LINK.finditer(sezione.corpo):
                url = match.group(2).strip()
                dove = f"in «{sezione.titolo}»"
                analisi = urlparse(url)
                if analisi.scheme not in ("http", "https") or not analisi.netloc:
                    errore(f"collegamento malformato {dove}: {url}")
                    continue
                if analisi.netloc.lower() in fidati:
                    continue
                # Un documento PDF del pack: sul sito o servito dal backend,
                # con la pagina dentro il documento.
                documento = self._documento(analisi)
                if documento is None:
                    continue
                if documento:
                    errore(f"collegamento a un documento {dove}: {documento}")
                    continue
                if analisi.netloc.lower().removeprefix("www.") != host:
                    errore(f"collegamento fuori dal sito {dove}: {url}")
                    continue
                if analisi.path.strip("/") not in self.percorsi:
                    # Chi legge ci clicca sopra per approfondire: uno slug che
                    # non esiste e' un 404 servito a un paziente.
                    errore(f"collegamento a una pagina inesistente {dove}: {url}")

        # --- lunghezza ---
        esenti = {t.lower() for t in self.wiki.sezioni_senza_limite}
        for sezione in page.sezioni:
            if famiglia.lunghezza_libera or sezione.titolo.lower() in esenti:
                continue
            testo = prosa(sezione.corpo)
            if len(testo) > self.wiki.caratteri_max_sezione:
                # Una sezione che cresce a ogni fonte senza mai essere
                # compressa rende la pagina illeggibile e fa crescere il
                # costo di ogni ingest che la tocca. La misura e' sul
                # contenuto: le citazioni non sono prosa da tagliare.
                avviso(
                    f"la sezione «{sezione.titolo}» supera la misura "
                    f"({len(testo):,} caratteri di testo, "
                    f"{len(sezione.corpo):,} con le citazioni): va riassunta"
                )

        # --- per approfondire ---
        approfondire = page.section("Per approfondire")
        if approfondire is None or approfondire.vuota:
            errore("«Per approfondire» assente o vuota: chi legge non ha dove andare")
        elif not approfondire.links():
            errore("«Per approfondire» non contiene alcun collegamento")

        # --- fonti dichiarate ---
        if not page.fonti:
            errore("nessuna fonte dichiarata nell'intestazione")
        vietate = famiglia.vietate_come_fonte
        for slug in page.fonti:
            natura = self.natura_per_slug.get(slug)
            if natura is None:
                errore(f"fonte inesistente fra le sorgenti: {slug}")
            elif natura in vietate:
                # Il controllo che impedisce a un racconto di diventare una prova.
                errore(
                    f"la sorgente «{slug}» è una {natura} e non può alimentare "
                    f"una pagina di tipo {page.tipo}"
                )

        # --- rimandi interni ---
        for destinazione in page.wikilinks():
            if destinazione not in slugs_esistenti:
                avviso(f"rimando a una pagina che non esiste: [[{destinazione}]]")

        return trovati

    def run(self) -> list[Finding]:
        pagine = self.store.pages()
        slugs = {p.slug for p in pagine}
        trovati: list[Finding] = []

        for path in self.store.files():
            if Page.load(path) is None:
                trovati.append(Finding(ERRORE, path.stem, "intestazione assente o illeggibile"))

        for page in pagine:
            trovati.extend(self.check_page(page, slugs))

        if not self.wiki.schema_file.exists():
            trovati.append(Finding(ERRORE, "(schema)", f"manca {self.wiki.schema_file.name}"))

        return trovati


def has_errors(findings: list[Finding]) -> bool:
    return any(f.livello == ERRORE for f in findings)
