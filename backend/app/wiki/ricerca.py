"""Ricerca lessicale BM25 sulle sezioni della wiki.

Scritta qui e non installata: centocinquanta pagine stanno in memoria, non
c'e' nulla da reindicizzare e nessun dato esce dal server. La citazione che
l'agente restituira' e' la pagina reale, non un vettore che le somiglia.

BM25 rispetto a un semplice conteggio aggiunge due correzioni che contano su
un corpus come questo:

- **la saturazione**: la decima occorrenza di «glioblastoma» in una sezione non
  vale quanto la prima. Senza, vincono le sezioni lunghe che ripetono;
- **la lunghezza**: una sezione di duemila caratteri ha piu' probabilita' di
  contenere un termine di una da trecento, e va normalizzata, altrimenti le
  pagine ricche soffocano quelle precise.

Il costo accettato e' che la ricerca lessicale non coglie i sinonimi. Si
compensa con l'indice: l'agente vede il vocabolario della wiki prima di
cercare, e cerca con le parole che la wiki usa.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from .collegamenti import prosa
from .config import WikiConfig
from .indice import Brano

_PAROLE = re.compile(r"[a-z0-9]{3,}")


def normalizza(testo: str) -> str:
    piatto = unicodedata.normalize("NFKD", testo.lower())
    return "".join(c for c in piatto if not unicodedata.combining(c))


def termini(testo: str) -> list[str]:
    return _PAROLE.findall(normalizza(testo))


@dataclass(frozen=True)
class Risultato:
    brano: Brano
    punteggio: float
    estratto: str


class Ricerca:
    """Un insieme di brani su cui cercare.

    Le statistiche sono calcolate su questo insieme e non sull'intera wiki:
    i racconti e le pagine di argomento parlano lingue diverse, e la rarita' di un
    termine va misurata dove lo si cerca.
    """

    def __init__(self, brani: list[Brano], wiki: WikiConfig) -> None:
        self.brani = brani
        self.wiki = wiki
        self._conteggi: list[dict[str, int]] = []
        self._lunghezze: list[int] = []
        self._df: dict[str, int] = {}
        pagine: dict[str, set[str]] = {}
        for brano in brani:
            # `prosa` e non `brano.testo`: una citazione porta il titolo della
            # fonte e il suo indirizzo, e contarli significa dare a una pagina
            # il peso delle parole di chi cita, non delle proprie. Una sezione
            # che rimanda sei volte ai numeri del notiziario risultava parlare
            # di «novita' della ricerca» sedici volte senza dirlo mai.
            parole = termini(prosa(brano.testo))
            conteggio: dict[str, int] = {}
            for parola in parole:
                conteggio[parola] = conteggio.get(parola, 0) + 1
            self._conteggi.append(conteggio)
            self._lunghezze.append(len(parole))
            for parola in conteggio:
                self._df[parola] = self._df.get(parola, 0) + 1
                pagine.setdefault(parola, set()).add(brano.slug)
        # Le parole dei nomi, contate a parte: una parola che sta solo nel
        # nome della pagina — «Chi siamo», il cui testo non dice mai
        # «siamo» — altrimenti avrebbe rarita' zero, e il premio del nome
        # non scatterebbe mai proprio dove serve.
        self._df_nomi: dict[str, int] = {}
        for brano in brani:
            for parola in set(termini(brano.nome)):
                self._df_nomi[parola] = self._df_nomi.get(parola, 0) + 1
        self._pagine = {brano.slug for brano in brani}
        self._df_pagine = {parola: len(dove) for parola, dove in pagine.items()}
        self._media = (sum(self._lunghezze) / len(self._lunghezze)) if brani else 0.0

    def _idf(self, parola: str) -> float:
        n = len(self.brani)
        df = self._df.get(parola, 0) or self._df_nomi.get(parola, 0)
        if df == 0:
            return 0.0
        # La forma con il mezzo evita che un termine presente ovunque prenda
        # peso negativo e ribalti la classifica.
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def _contenuto(self, domanda: str) -> list[str]:
        """Le parole della domanda che dicono di cosa parla.

        Le parole di servizio si tolgono dalla domanda e non dai documenti:
        sono rare in una prosa scritta, quindi BM25 darebbe loro un peso alto
        e la pagina che per caso contiene «chi» vincerebbe su quella che parla
        dell'argomento.

        Anche le parole di data se ne vanno: «ultime» e «recenti» dicono
        quando, non di cosa, e lasciarle dentro faceva vincere le pagine che
        per caso le contengono. Dove contano — la successione di un periodico
        — sono lette a parte, prima di arrivare qui.
        """
        scarto = self.wiki.parole_vuote | self.wiki.parole_recenti
        parole = [p for p in termini(domanda) if p not in scarto]
        # I sinonimi del pack si aggiungono, non sostituiscono: «chi siete?»
        # cerca «siete» e «siamo», e vince la pagina che dice una delle due.
        sinonimi = self.wiki.sinonimi
        con = [s for p in parole for s in (p, *sinonimi.get(p, ())) if s not in scarto]
        return list(dict.fromkeys(con))

    def _parole(self, domanda: str) -> list[str]:
        """Su cosa cercare. Se la domanda non porta nessuna parola di
        contenuto si cerca su tutte: meglio un risultato discutibile che
        nessuno."""
        return self._contenuto(domanda) or termini(domanda)

    def discrimina(self, domanda: str) -> bool:
        """Se almeno una parola della domanda distingue un documento dagli altri.

        «Glioblastoma» e «ricerca» compaiono in quasi tutti i numeri del
        notiziario e non ne indicano nessuno; «metformina» in due, e indica
        quelli. La soglia e' la stessa con cui l'ingest decide se una parola
        puo' essere una chiave: presente in piu' della meta' dei documenti,
        non dice niente.

        Si conta per pagina e non per sezione, che e' l'unita' della ricerca:
        «ricerca» sta in ventuno numeri su trentadue e non ne indica nessuno,
        ma stando solo nella sezione delle notizie e non in quella di
        apertura risultava presente in ventuno sezioni su sessantaquattro —
        un terzo — e sembrava discriminare.
        """
        n = len(self._pagine)
        if not n:
            return False
        soglia = self.wiki.frequenza_massima_chiave * n
        return any(
            0 < self._df_pagine.get(p, 0) <= soglia
            for p in self._contenuto(domanda)
        )

    def cerca(self, domanda: str, quanti: int | None = None) -> list[Risultato]:
        parole = self._parole(domanda)
        if not parole or not self.brani:
            return []

        k1, b = self.wiki.bm25_k1, self.wiki.bm25_b
        quanti = quanti or self.wiki.risultati_ricerca
        fuori: list[Risultato] = []

        for i, brano in enumerate(self.brani):
            conteggio, lunghezza = self._conteggi[i], self._lunghezze[i]
            parole_titolo = termini(f"{brano.nome} {brano.sezione}")
            titolo = set(parole_titolo)
            # Quanto del nome e' coperto dalla domanda. Senza questo,
            # «parvovirus-bevacizumab» prende lo stesso premio di
            # «bevacizumab» su una ricerca di «bevacizumab», e con una pagina
            # piu' corta lo supera: un nome lungo ha piu' occasioni di
            # agganciare per caso, e il premio va diviso fra le sue parole.
            # Solo il nome della pagina: le parole del titolo di sezione —
            # «Che cos'è», «Stato attuale» — non dicono di cosa parla, e
            # contarle diluirebbe il premio di chi ha il nome giusto.
            nome = set(termini(brano.nome))
            copertura = len(nome & set(parole)) / len(nome) if nome else 0.0
            punteggio = 0.0
            for parola in parole:
                idf = self._idf(parola)
                if not idf:
                    continue
                tf = conteggio.get(parola, 0)
                if tf:
                    norma = 1 - b + b * (lunghezza / self._media if self._media else 1)
                    punteggio += idf * (tf * (k1 + 1)) / (tf + k1 * norma)
                if parola in titolo:
                    # Chi cerca «temozolomide» vuole la pagina che si chiama
                    # cosi', non quella che la nomina di sfuggita.
                    punteggio += idf * self.wiki.peso_nome * copertura
            if punteggio > 0:
                fuori.append(Risultato(brano, punteggio, self._estratto(brano, parole)))

        fuori.sort(key=lambda r: (-r.punteggio, r.brano.chiave))
        return fuori[:quanti]

    def _estratto(self, brano: Brano, parole: list[str]) -> str:
        """Il pezzo di testo attorno alla prima corrispondenza.

        Serve all'agente per decidere se vale la pena leggere la pagina: un
        brano che comincia sempre dall'inizio della sezione non lo aiuta a
        distinguere.
        """
        misura = self.wiki.caratteri_brano
        # Senza le citazioni: l'estratto serve a decidere se leggere la
        # pagina, e un indirizzo tagliato a meta' occupa contesto per dare
        # in cambio spazzatura. I collegamenti veri arrivano con wiki_read.
        testo = " ".join(prosa(brano.testo).split())
        if len(testo) <= misura:
            return testo

        piatto = normalizza(testo)
        posizione = min(
            (p for p in (piatto.find(w) for w in parole) if p >= 0),
            default=0,
        )
        inizio = max(0, posizione - misura // 3)
        # Non si taglia a meta' di una parola.
        if inizio:
            spazio = testo.find(" ", inizio)
            inizio = spazio + 1 if 0 <= spazio < inizio + 40 else inizio
        pezzo = testo[inizio:inizio + misura].rstrip()
        return ("… " if inizio else "") + pezzo + ("…" if inizio + misura < len(testo) else "")
