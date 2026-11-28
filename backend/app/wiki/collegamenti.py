"""Riparazione deterministica dei collegamenti alle sorgenti.

Il modello l'indirizzo ce l'ha gia' pronto da incollare, eppure lo trascrive
storpiato in quattro modi ricorrenti: raddoppia lo schema («httpshttps://»),
tronca o sbaglia lo slug, lascia un segnaposto letterale, oppure dimentica il
«](» e fa colare il titolo dentro lo spazio dell'indirizzo.

Nessuno di questi casi richiede un modello per essere risolto. Ogni citazione
nasce da una sorgente che sta su disco con il suo indirizzo vero, e il testo
del collegamento ne riporta il titolo: basta riconoscerlo. Un link rotto porta
un paziente su un 404 proprio quando ha deciso di approfondire — ed e' il
rimando alla pagina originale la ragione per cui la wiki cita.

La soglia e' volutamente alta. Un collegamento riparato male manda chi legge
sull'articolo sbagliato, che e' peggio di un 404: nel dubbio si segnala e si
lascia decidere a una persona.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urlparse

# Volutamente piu' permissiva di `page.MARKDOWN_LINK`, che pretende uno schema
# valido e per questo i collegamenti storpiati non li vede nemmeno: e' il
# motivo per cui questo difetto e' rimasto invisibile per tutta la Fase 3.
LINK = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")

# La forma senza «](»: una parentesi aperta, il titolo, e poi il nulla.
SENZA_INDIRIZZO = re.compile(r"\(\[([^\]()]{15,}?)\)")

SCHEMA_RIPETUTO = re.compile(r"^(?:https?)+(?=https?://)", re.IGNORECASE)

# La citazione come compare nel testo: ([Titolo](indirizzo), anno).
CITAZIONE_INTERA = re.compile(r"\(\[[^\]]*\]\(https?://[^)\s]+\)[^)]*\)")


def prosa(testo: str) -> str:
    """Il testo al netto delle citazioni.

    La misura di una sezione riguarda quanto contenuto porta, non quanto
    markup: chi legge vede un link, non un indirizzo di duecento caratteri.
    Contare le citazioni significherebbe punire una sezione perche' cita
    molto, che e' l'opposto di cio' che questa wiki chiede.
    """
    return CITAZIONE_INTERA.sub("", testo)

SOGLIA_SLUG = 0.82
SOGLIA_TITOLO = 0.80
SOGLIA_HOST = 0.70

# Etichette che non dicono nulla senza il loro collegamento.
GENERICHE = {"fonte", "link", "qui", "fonte originale", "articolo"}


def normalizza(testo: str) -> str:
    """Riduce un titolo alla sua forma confrontabile.

    Gli apostrofi tipografici, gli accenti e la punteggiatura sono esattamente
    cio' che il modello ricopia male: toglierli e' quello che rende il
    confronto utile.
    """
    piatto = unicodedata.normalize("NFKD", testo.lower())
    piatto = "".join(c for c in piatto if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", piatto).split())


def _somiglianza(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


@dataclass(frozen=True)
class Riparazione:
    pagina: str
    prima: str
    dopo: str
    come: str


@dataclass(frozen=True)
class Irreparabile:
    pagina: str
    testo: str
    url: str
    motivo: str


class Riparatore:
    """Conosce le sorgenti, e quindi gli indirizzi veri."""

    def __init__(self, sorgenti: list[dict[str, str]], site: str) -> None:
        self.host = urlparse(site).netloc.lower().removeprefix("www.")
        self.url_per_slug: dict[str, str] = {}
        # I percorsi veri, dall'indirizzo di ogni sorgente: lo slug non basta
        # dove il sito mette la data prima (/2024/12/25/slug/).
        self.percorsi: set[str] = set()
        self.titoli: list[tuple[str, str]] = []  # (titolo normalizzato, slug)
        for dati in sorgenti:
            slug = str(dati.get("slug", ""))
            if not slug:
                continue
            self.url_per_slug[slug] = str(dati.get("url", ""))
            self.percorsi.add(urlparse(self.url_per_slug[slug]).path.strip("/") or slug)
            titolo = str(dati.get("titolo", ""))
            if titolo:
                self.titoli.append((normalizza(titolo), slug))
        self.titolo_per_slug = {
            slug: titolo for titolo, slug in
            ((str(d.get("titolo", "")), str(d.get("slug", ""))) for d in sorgenti)
            if slug
        }

    # ---------- riconoscimento ----------

    def _slug_dall_url(self, url: str) -> str | None:
        """Estrae lo slug se l'indirizzo e' o assomiglia al nostro sito."""
        pulito = SCHEMA_RIPETUTO.sub("", url.strip())
        analisi = urlparse(pulito)
        if not analisi.netloc:
            return None
        host = analisi.netloc.lower().removeprefix("www.")
        if host != self.host and _somiglianza(host, self.host) < SOGLIA_HOST:
            return None  # Un sito altrui: non e' cosa nostra da riparare.
        return analisi.path.strip("/").split("/")[-1] or None

    def _per_slug(self, candidato: str) -> tuple[str, str] | None:
        if candidato in self.url_per_slug:
            return candidato, "indirizzo"
        migliore, punteggio = None, 0.0
        for slug in self.url_per_slug:
            p = _somiglianza(candidato, slug)
            # Il troncamento e' il guasto piu' frequente: «...-standard-di$cur»
            # per «...-standard-di-cura». Il prefisso lo riconosce dove la
            # somiglianza complessiva si perde sulla coda mancante.
            if slug.startswith(candidato) and len(candidato) >= 25:
                p = max(p, 0.95)
            if p > punteggio:
                migliore, punteggio = slug, p
        if migliore and punteggio >= SOGLIA_SLUG:
            return migliore, "slug"
        return None

    def _per_titolo(self, testo: str) -> tuple[str, str] | None:
        atteso = normalizza(testo)
        if len(atteso) < 15:
            return None
        migliore, punteggio = None, 0.0
        for titolo, slug in self.titoli:
            p = _somiglianza(atteso, titolo)
            # Il modello abbrevia: «Glioblastoma Navigator: online la nuova[...]».
            if len(atteso) >= 25 and titolo.startswith(atteso):
                p = max(p, 0.95)
            if p > punteggio:
                migliore, punteggio = slug, p
        if migliore and punteggio >= SOGLIA_TITOLO:
            return migliore, "titolo"
        return None

    def risolvi(self, testo: str, url: str) -> tuple[str, str] | None:
        """Restituisce (slug, come) oppure None se non e' abbastanza sicuro."""
        candidato = self._slug_dall_url(url)
        if candidato:
            trovato = self._per_slug(candidato)
            if trovato:
                return trovato
        return self._per_titolo(testo)

    # ---------- riscrittura ----------

    def _rimpiazzo(self, slug: str, testo_originale: str) -> str:
        titolo = self.titolo_per_slug.get(slug) or testo_originale
        return f"[{titolo}]({self.url_per_slug[slug]})"

    def ripara_testo(
        self, corpo: str, pagina: str
    ) -> tuple[str, list[Riparazione], list[Irreparabile]]:
        fatte: list[Riparazione] = []
        arrese: list[Irreparabile] = []

        def valido(url: str) -> bool:
            analisi = urlparse(url.strip())
            if analisi.scheme not in ("http", "https"):
                return False
            if analisi.netloc.lower().removeprefix("www.") != self.host:
                return False
            # Il percorso deve essere esattamente quello di una sorgente:
            # «/pre//articolo» finisce su un 404 anche se l'ultimo segmento
            # e' giusto.
            percorso = analisi.path.strip("/")
            return percorso in self.percorsi or percorso in self.url_per_slug

        def nostro(url: str) -> bool:
            """Un indirizzo che intendeva essere nostro, per quanto storpiato."""
            if self._slug_dall_url(url) is not None:
                return True
            host = urlparse(url.strip()).netloc
            if not host:
                return True
            # Un host che somiglia al nostro e' il nostro scritto male: lo
            # stesso confronto con cui `risolvi` accetta di ripararlo. Prima
            # qui si cercava il nome del dominio di gbm dentro l'indirizzo,
            # che per un altro pack non vuol dire niente.
            if _somiglianza(host.lower().removeprefix("www."), self.host) >= SOGLIA_HOST:
                return True
            # «www.glib... » non e' un sito altrui: e' un nome troncato a
            # meta'. Un dominio vero finisce con un suffisso alfabetico.
            return not re.fullmatch(r"[a-z]{2,}", host.rsplit(".", 1)[-1].lower())

        def su_link(match: re.Match[str]) -> str:
            testo, url = match.group(1), match.group(2).strip()
            if valido(url):
                return match.group(0)
            if not nostro(url):
                return match.group(0)  # Un sito esterno: lo segnala `check`.
            trovato = self.risolvi(testo, url)
            if trovato is None:
                arrese.append(Irreparabile(pagina, testo[:70], url[:90],
                                           "titolo non riconosciuto"))
                return match.group(0)
            slug, come = trovato
            nuovo = self._rimpiazzo(slug, testo)
            fatte.append(Riparazione(pagina, url[:70], slug, come))
            return nuovo

        def su_senza_indirizzo(match: re.Match[str]) -> str:
            grezzo = match.group(1)
            # Il titolo e' la parte prima che il testo degeneri in frammenti
            # di indirizzo o in punteggiatura di servizio. Il frammento di
            # indirizzo, pero', non si butta: e' un secondo indizio.
            testo = re.split(r"https?|\{|\\\\|/\)", grezzo)[0]
            testo = re.sub(r"[{}\[\]]", " ", testo).strip(" .,:;'\"/\\")
            frammento = re.search(r"https?[a-z]*://[^\s'\"<>,;]+", grezzo)
            trovato = self.risolvi(testo, frammento.group(0) if frammento else "")
            if trovato is None:
                arrese.append(Irreparabile(pagina, grezzo[:70], "(nessun indirizzo)",
                                           "titolo non riconosciuto"))
                return match.group(0)
            slug, _ = trovato
            fatte.append(Riparazione(pagina, grezzo[:70], slug, "senza indirizzo"))
            return f"({self._rimpiazzo(slug, testo)}"

        corpo = LINK.sub(su_link, corpo)
        corpo = SENZA_INDIRIZZO.sub(su_senza_indirizzo, corpo)
        return corpo, fatte, arrese


SOGLIA_WIKILINK = 0.85


def _contiene_in_ordine(slug: str, parole: list[str]) -> bool:
    """Le parole compaiono tutte nello slug, nell'ordine dato."""
    resto = slug.split("-")
    for parola in parole:
        if parola not in resto:
            return False
        resto = resto[resto.index(parola) + 1:]
    return True


def ripara_wikilinks(
    corpo: str, pagina: str, slugs_esistenti: set[str]
) -> tuple[str, list[Riparazione], list[Irreparabile]]:
    """Rimette in rotta i rimandi interni scritti con un refuso.

    Un `[[gliobott]]` non e' un collegamento a una pagina mancante: e' un
    collegamento a una pagina che esiste, scritto male. Distinguere i due casi
    conta, perche' il primo si corregge e il secondo e' una lacuna della wiki.
    """
    from .page import WIKILINK

    fatte: list[Riparazione] = []
    arrese: list[Irreparabile] = []

    def sostituisci(match: re.Match[str]) -> str:
        destinazione = match.group(1)
        if destinazione in slugs_esistenti:
            return match.group(0)
        # Il guasto tipico e' una parola saltata: «curarsi-regione» per
        # «curarsi-fuori-regione». La somiglianza complessiva non lo coglie —
        # la parola mancante pesa troppo — ma la sottosequenza si'. Vale solo
        # se una sola pagina la soddisfa: due candidate significano che non
        # sappiamo quale intendesse, e allora si chiede a una persona.
        parole = destinazione.split("-")
        if len(parole) >= 2:
            contenenti = [s for s in slugs_esistenti if _contiene_in_ordine(s, parole)]
            if len(contenenti) == 1:
                fatte.append(Riparazione(pagina, destinazione, contenenti[0], "rimando"))
                return f"[[{contenenti[0]}]]"

        migliore, punteggio = None, 0.0
        for slug in slugs_esistenti:
            p = _somiglianza(destinazione, slug)
            if p > punteggio:
                migliore, punteggio = slug, p
        if migliore and punteggio >= SOGLIA_WIKILINK:
            fatte.append(Riparazione(pagina, destinazione, migliore, "rimando"))
            return f"[[{migliore}]]"
        arrese.append(Irreparabile(pagina, destinazione, "(rimando interno)",
                                   "nessuna pagina somigliante"))
        return match.group(0)

    return WIKILINK.sub(sostituisci, corpo), fatte, arrese


def pota_esterni(
    page, host: str, fidati: set[str]
) -> list[str]:
    """Toglie il collegamento a un dominio non fidato, lasciando il testo.

    Rifiutare l'intera pagina per un collegamento perderebbe tutte le notizie
    di un numero bimestrale per colpa di due link: fra le fonti di quei numeri,
    accanto a PubMed e Nature, ci sono testate di divulgazione scientifica e
    perfino una piattaforma di raccolta fondi. Il titolo della notizia resta,
    il collegamento no — chi vuole risalire trova comunque l'articolo del sito
    in «Per approfondire».
    """
    potati: list[str] = []

    def togli_intero(match: re.Match[str]) -> str:
        """«([fonte](indirizzo))» sparisce per intero, parentesi comprese.

        Toglierne solo il collegamento lascia «()», che sembra un difetto di
        composizione; toglierne solo l'indirizzo lascia «(fonte)», che sembra
        un rimando e non porta da nessuna parte.
        """
        url = match.group(2).strip()
        netloc = urlparse(url).netloc.lower()
        if netloc == host or netloc.removeprefix("www.") == host or netloc in fidati:
            return match.group(0)
        potati.append(url)
        return ""

    def sostituisci(match: re.Match[str]) -> str:
        testo, url = match.group(1), match.group(2).strip()
        netloc = urlparse(url).netloc.lower()
        if netloc == host or netloc.removeprefix("www.") == host or netloc in fidati:
            return match.group(0)
        potati.append(url)
        # «([fonte](indirizzo))» diventerebbe «(fonte)», che non porta da
        # nessuna parte e sembra un refuso: se l'etichetta non dice nulla di
        # suo, sparisce con il collegamento.
        return "" if testo.strip().lower() in GENERICHE else testo

    generico = "|".join(sorted(GENERICHE, key=len, reverse=True))
    avvolto = re.compile(
        rf"\s*\(\s*\[(?:{generico})\]\(([^)\s]*)\)\s*\)",
        re.IGNORECASE,
    )

    def togli_avvolto(match: re.Match[str]) -> str:
        url = match.group(1).strip()
        netloc = urlparse(url).netloc.lower()
        if netloc == host or netloc.removeprefix("www.") == host or netloc in fidati:
            return match.group(0)
        potati.append(url)
        return ""

    for sezione in page.sezioni:
        sezione.corpo = avvolto.sub(togli_avvolto, sezione.corpo)
        sezione.corpo = LINK.sub(sostituisci, sezione.corpo)
    return potati
