"""Recupero: le pagine pertinenti entrano nel contesto, senza che nessuno scelga.

Il primo disegno di questa fase dava al modello degli strumenti e gli lasciava
decidere cosa cercare e cosa aprire. Misurandolo, **tutti** i difetti stavano
in quelle decisioni: leggeva una pagina sola mentre cinque erano recuperabili,
sceglieva l'insieme sbagliato, rispondeva da un elenco senza aprirlo. Alla
domanda «come posso sostenere l'associazione?» ha letto la pagina
dell'associazione e non ha aperto quella che si chiama «contributi».

Recuperare le pagine pertinenti non e' una decisione: e' un'operazione
meccanica, e la fa il codice. Le cinque pagine migliori stanno in tremila
token — contro i centotrentamila disponibili — quindi non c'e' nemmeno un
motivo di costo per delegarla.

E' lo stesso disegno con cui l'ingest della Fase 3 ha scritto 153 pagine con
1.180 citazioni valide: una fonte, il contesto pertinente, una chiamata sola.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..sources.store import SourceStore
from ..wiki.config import WikiConfig
from ..wiki.indice import Indice
from ..wiki.ricerca import Ricerca, termini

COLLEGAMENTO = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")

# Quando i numeri arrivano in ordine di data e non di pertinenza, dirlo cambia
# la risposta: senza, il modello elenca cio' che trova senza sapere di avere
# davanti proprio gli ultimi, e aggiunge un «potrebbero essercene di piu'
# recenti» che non e' vero.
PIU_RECENTI = " (I PIÙ RECENTI, DAL PIÙ NUOVO AL PIÙ VECCHIO)"


@dataclass
class Contesto:
    testo: str = ""
    # Gli indirizzi che la risposta puo' citare: quelli delle pagine
    # recuperate adesso.
    leciti: set[str] = field(default_factory=set)
    pagine: list[str] = field(default_factory=list)

    @property
    def vuoto(self) -> bool:
        return not self.pagine


def query(messaggi: list[dict[str, Any]], turni: int = 3) -> str:
    """La domanda da cercare, ricavata dalla conversazione e non dall'ultimo
    messaggio.

    «E gli effetti collaterali?» da sola recupera le pagine sugli effetti
    collaterali di qualunque cosa. Il soggetto sta nel turno precedente, e
    tenerne conto e' l'unico modo perche' una domanda di seguito trovi le
    pagine giuste senza chiedere a un modello di riformularla.
    """
    domande = [m["content"] for m in messaggi if m.get("role") == "user"]
    recenti = domande[-turni:]
    if not recenti:
        return ""
    # L'ultima pesa di piu': e' quella a cui si risponde.
    return " ".join(recenti[:-1] + [recenti[-1], recenti[-1]])


class Recupero:
    def __init__(
        self,
        indice: Indice,
        wiki: WikiConfig,
        sorgenti: SourceStore,
        site: str = "",
    ) -> None:
        self.indice = indice
        self.wiki = wiki
        self.sorgenti = sorgenti
        # Serve a riparare un indirizzo ricopiato male, non a costruirne.
        self.site = site
        self.argomenti = Ricerca(indice.argomenti, wiki)
        self._schede: dict[str, tuple[str, str, str, str]] | None = None

    # ---------- citazioni pronte ----------

    def _schede_fonti(self) -> dict[str, tuple[str, str, str, str]]:
        if self._schede is None:
            self._schede = {
                str(dati.get("slug", path.stem)): (
                    str(dati.get("titolo", path.stem)),
                    str(dati.get("url", "")),
                    str(dati.get("pubblicato", ""))[:4],
                    str(dati.get("pubblicato", ""))[:10],
                )
                for path, dati in self.sorgenti.all_frontmatter()
            }
        return self._schede

    def citazioni_di(self, slug: str) -> list[str]:
        """I collegamenti della pagina, gia' formati.

        Nella Fase 3 l'ingest dava la citazione pronta da incollare e
        funzionava; farla estrarre dalla prosa produceva prime stesure senza
        fonti, e un giro di correzione ogni due risposte.
        """
        page = self.indice.pagina(slug)
        if page is None:
            return []
        schede = self._schede_fonti()
        fuori = []
        for fonte in page.fonti:
            titolo, url, anno, _ = schede.get(fonte, ("", "", "", ""))
            if not url:
                continue
            fuori.append(f"([{titolo.replace('[', '').replace(']', '')}]({url}), {anno})")
        return fuori

    # ---------- recupero ----------

    def _chiede_le_ultime(self, domanda: str) -> bool:
        return bool(self.wiki.parole_recenti & set(termini(domanda)))

    def _ultimi(self, tipo: str, quanti: int) -> list[str]:
        """Gli ultimi numeri di una famiglia che si legge in successione.

        Per un periodico «le ultime novita'» non e' una domanda di pertinenza:
        e' una posizione nella serie, e la posizione e' un dato. La ricerca
        lessicale non la vede — «ultime» non compare nei numeri — e rispondeva
        mescolando il 2025 con il 2021.

        L'ordine e' quello con cui `incatena` lega i numeri fra loro: la data
        di pubblicazione della fonte. Due ordini diversi della stessa serie
        sarebbero una contraddizione visibile a chi legge.
        """
        date = self._schede_fonti()
        numeri = [
            (min((date.get(f, ("", "", "", ""))[3] for f in page.fonti), default=""), slug)
            for slug, page in self.indice.pagine.items()
            if page.tipo == tipo
        ]
        numeri.sort(key=lambda n: n[1])
        numeri.sort(key=lambda n: n[0], reverse=True)
        return [slug for _, slug in numeri[:quanti]]

    def _prime(self, ricerca: Ricerca, domanda: str, quante: int) -> list[str]:
        visti: list[str] = []
        for r in ricerca.cerca(domanda, quante * 4):
            if r.brano.slug not in visti:
                visti.append(r.brano.slug)
            if len(visti) >= quante:
                break
        return visti

    def per(self, domanda: str) -> Contesto:
        contesto = Contesto()
        if not domanda.strip():
            return contesto

        scelte = [
            (slug, "PAGINA DI ARGOMENTO")
            for slug in self._prime(self.argomenti, domanda, self.wiki.pagine_in_contesto)
        ]
        # Ogni famiglia con un insieme suo porta la sua quota: la dichiara lei,
        # cosi' aggiungerne una non tocca questo codice.
        for tipo in self.wiki.tipi_separati:
            quota = self.wiki.quota_di(tipo)
            if not quota:
                continue
            brani = [b for b in self.indice.separate if b.tipo == tipo]
            ricerca = Ricerca(brani, self.wiki)
            famiglia = self.wiki.family_of(tipo)
            # Come si presenta al modello una pagina che non e' di argomento:
            # lo dichiara la famiglia, perche' dice che cosa e' quella pagina.
            etichetta = (famiglia.etichetta if famiglia else "") or tipo.upper()
            # «Le ultime» si prende per data, ma solo se la domanda non nomina
            # nient'altro: «le ultime novita' sulla metformina» resta una
            # ricerca per argomento, altrimenti il farmaco andrebbe perso
            # perche' non compare nell'ultimo numero.
            per_data = (
                famiglia is not None
                and famiglia.in_successione
                and self._chiede_le_ultime(domanda)
                and not ricerca.discrimina(domanda)
            )
            if per_data:
                scelte += [
                    (slug, etichetta + PIU_RECENTI)
                    for slug in self._ultimi(tipo, quota)
                ]
            else:
                scelte += [
                    (slug, etichetta)
                    for slug in self._prime(ricerca, domanda, quota)
                ]

        pezzi = []
        for slug, etichetta in scelte:
            page = self.indice.pagina(slug)
            if page is None:
                continue
            contesto.pagine.append(slug)
            contesto.leciti |= self.indice.collegamenti.get(slug, set())
            citazioni = self.citazioni_di(slug)
            # Cio' che si offre al modello dicendo «usa questo» dev'essere
            # accettato quando lo usa. I due insiemi non coincidono da soli:
            # i leciti vengono dagli indirizzi scritti nella pagina, le
            # citazioni pronte dalle sue fonti dichiarate, e una fonte puo'
            # comparire fra le seconde e non fra i primi.
            for citazione in citazioni:
                contesto.leciti |= set(COLLEGAMENTO.findall(citazione))
            pezzi.append(
                f"===== {etichetta}: {slug} =====\n{page.render()}"
                + (
                    "\nCOLLEGAMENTI DA USARE per le affermazioni che ricavi da "
                    "questa pagina, copiati esattamente:\n" + "\n".join(citazioni)
                    if citazioni
                    else ""
                )
            )
        if not pezzi:
            # Nessuna corrispondenza: e' il limite della ricerca lessicale, che
            # la constitution mette in conto e compensa con l'indice.
            # «Qualcuno ce l'ha fatta?» non contiene una sola parola presente
            # nel corpus, eppure quarantacinque racconti esistono: mostrare di
            # cosa parla la wiki permette di dirlo, invece di rispondere che
            # non si sa nulla.
            contesto.testo = (
                "Nessuna pagina corrisponde a questa domanda. Ecco di cosa "
                "parla la documentazione: puoi dire che su questo non c'e' "
                "nulla, e indicare gli argomenti vicini che vedi qui, "
                "chiedendo se interessano, chiamandoli con il loro nome. NON "
                "citare nulla: questi sono titoli, non pagine.\n\n"
                + "\n".join(
                    f"- {nome}" + (f": {riga[:110]}" if riga else "")
                    for nome, _tipo, riga in self.indice.elenco()
                )
            )
            return contesto

        contesto.testo = "\n\n".join(pezzi)
        return contesto


def gia_verificati(messaggi: list[dict[str, Any]]) -> set[str]:
    """Gli indirizzi usciti in una risposta precedente.

    Erano stati verificati allora, contro le pagine recuperate in quel turno.
    Rifiutarli adesso perche' quelle pagine non sono piu' nel contesto
    significherebbe impedire al modello di riprendere una citazione che aveva
    dato due turni fa, ed e' corretta.
    """
    fuori: set[str] = set()
    for m in messaggi:
        if m.get("role") == "assistant":
            fuori |= set(COLLEGAMENTO.findall(str(m.get("content") or "")))
    return fuori
