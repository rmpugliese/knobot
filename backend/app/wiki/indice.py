"""L'indice della wiki tenuto in memoria, per la lettura.

La wiki cambia quando gira un ingest, cioe' fuori dal servizio: rileggere
centocinquanta file a ogni domanda sarebbe spreco. Si carica una volta
all'avvio e si ricarica su richiesta.

L'unita' di ricerca e' la **sezione**, non la pagina. Una pagina intera
restituisce troppo contesto per una domanda precisa, e le sezioni sono gia'
l'articolazione della wiki: chi chiede «e' cambiato qualcosa su Optune?»
dovrebbe atterrare in «Come e' cambiato nel tempo», non in cima alla pagina.

I racconti stanno in un insieme separato dalle pagine di argomento. La separazione
e' qui, nella struttura, e non nel giudizio del modello: una testimonianza non
e' evidenza clinica, e il modo per garantirlo non e' chiedere a un modello di
ricordarsene.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import WikiConfig
from .page import Page
from .store import WikiStore

COLLEGAMENTO = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")


@dataclass(frozen=True)
class Brano:
    """Una sezione di una pagina: cio' che la ricerca restituisce."""

    slug: str
    nome: str
    tipo: str
    sezione: str
    testo: str

    @property
    def chiave(self) -> str:
        return f"{self.slug}#{self.sezione}"


@dataclass
class Indice:
    pagine: dict[str, Page] = field(default_factory=dict)
    argomenti: list[Brano] = field(default_factory=list)
    # I brani delle famiglie che hanno un insieme loro: racconti e
    # periodici, che non competono con le pagine di argomento.
    separate: list[Brano] = field(default_factory=list)
    # slug della pagina -> collegamenti al sito che contiene. E' cio' che
    # permette di dire se una citazione comparsa in una risposta viene
    # davvero da una pagina letta, o se il modello se l'e' inventata.
    collegamenti: dict[str, set[str]] = field(default_factory=dict)

    @property
    def brani(self) -> list[Brano]:
        return self.argomenti + self.separate

    def pagina(self, slug: str) -> Page | None:
        return self.pagine.get(slug)

    def slug_simili(self, slug: str, quanti: int = 3) -> list[str]:
        """Per dire al modello «non esiste, forse intendevi» invece di un errore."""
        from difflib import get_close_matches

        return get_close_matches(slug, self.pagine, n=quanti, cutoff=0.6)

    def elenco(self) -> list[tuple[str, str, str]]:
        """Nome, tipo e prima riga: il vocabolario, non il contenuto.

        Il nome e non lo slug: questo elenco finisce davanti al modello, e
        il modello ripete cio' che vede. Con gli slug rispondeva
        «chi-siamo, servizi-pmi» a una persona.

        La ricerca lessicale non coglie i sinonimi. L'agente vede di cosa
        parla la wiki prima di cercare, e cosi' cerca con le parole giuste.
        """
        fuori = []
        for slug, page in sorted(self.pagine.items()):
            breve = page.section("In breve")
            riga = " ".join(breve.corpo.split()) if breve else ""
            fuori.append((page.nome, page.tipo, riga))
        return fuori


def _sezioni_di_contenuto(page: Page, wiki: WikiConfig) -> list[tuple[str, str]]:
    """Le sezioni che portano contenuto.

    «Collegate» e' un elenco di rimandi e «Per approfondire» un elenco di
    indirizzi: cercarci dentro riempirebbe i risultati di pagine che non
    parlano dell'argomento, ma lo nominano soltanto.
    """
    famiglia = wiki.family_of(page.tipo)
    ammesse = (
        {t.lower() for t in famiglia.content_sections} if famiglia else set()
    )
    # Le sezioni che il pack vuole cercabili sempre. Per gbm «In breve», che
    # non porta citazioni proprie ma e' la frase piu' concisa su cosa sia una
    # pagina: lasciarla fuori dall'indice rendeva invisibile «il sito e' stato
    # creato da Roberto Pugliese» a chi cercava quel nome. Non citare e non
    # essere cercabile sono due cose diverse. Qui c'erano anche «Il racconto»
    # e «In dettaglio», che il pack dichiara gia' fra le sezioni di contenuto.
    ammesse |= {t.lower() for t in wiki.sezioni_sempre_cercate}
    return [
        (s.titolo, s.corpo)
        for s in page.sezioni
        if s.corpo.strip() and s.titolo.lower() in ammesse
    ]


def costruisci(wiki: WikiConfig) -> Indice:
    indice = Indice()
    # Chi ha un insieme suo lo dichiara nella sua famiglia. Le pagine
    # istituzionali non lo dichiarano: sono fattuali e stanno con le altre.
    separati = set(wiki.tipi_separati)

    for page in WikiStore(wiki).pages():
        indice.pagine[page.slug] = page
        testo_intero = "\n".join(s.corpo for s in page.sezioni)
        indice.collegamenti[page.slug] = set(COLLEGAMENTO.findall(testo_intero))

        dove = indice.separate if page.tipo in separati else indice.argomenti
        for titolo, corpo in _sezioni_di_contenuto(page, wiki):
            dove.append(
                Brano(
                    slug=page.slug,
                    nome=page.nome,
                    tipo=page.tipo,
                    sezione=titolo,
                    testo=corpo,
                )
            )
    return indice


def carica(config_path: Path | None = None) -> Indice:
    return costruisci(WikiConfig.load(config_path) if config_path else WikiConfig.load())
