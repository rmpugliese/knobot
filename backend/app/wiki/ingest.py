"""Ingest: una fonte alla volta, fusa con quello che la wiki gia' contiene.

L'integrazione e' il prodotto. Scrivere ogni pagina in isolamento dalle proprie
fonti produrrebbe pagine che affermano le stesse cose per conto loro, e magari
in modo divergente: esattamente l'incoerenza che la wiki esiste per eliminare.

Il modello non fa l'agente. L'orchestrazione e' qui: si sceglie la fonte, si
ricavano dalla mappa le pagine che tocca, e si passa al modello lo schema, il
testo della fonte e il contenuto attuale di quelle pagine. Il modello
restituisce il testo aggiornato, e nient'altro.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..llm.client import LLMError
from ..sources.store import SourceStore
from .check import ERRORE, Checker
from .collegamenti import Riparatore, pota_esterni
from .config import WikiConfig
from .mapping import Voce
from .page import MARKDOWN_LINK, Page, Section
from .prompts import (
    DA_SORGENTE_SISTEMA,
    DA_SORGENTE_UTENTE,
    NUMERO_NEUTRO,
    NUMERO_SISTEMA,
    NUMERO_UTENTE,
    OPERA_NEUTRA,
    REDAZIONE_SISTEMA,
    REDAZIONE_UTENTE,
    scheletro,
)
from .store import WikiStore


def ordina_sorgenti(
    righe: list[tuple[Path, dict]], ultime_per_titolo: tuple[str, ...]
) -> list[Path]:
    """Prima il materiale stabile, poi le notizie in ordine cronologico.

    Le notizie vanno lette dalla piu' vecchia alla piu' recente: cosi' il
    documento sul fallimento di uno studio trova nella wiki l'ottimismo
    precedente e lo supera, ed e' da quell'attrito che nasce la sezione sulle
    informazioni superate. Al contrario, la wiki registrerebbe come attuale lo
    stato piu' vecchio: il danno che questa fase deve prevenire.
    """
    schemi = [re.compile(s, re.IGNORECASE) for s in ultime_per_titolo]

    def e_notizia(dati: dict) -> bool:
        titolo = str(dati.get("titolo", ""))
        return any(s.search(titolo) for s in schemi)

    def chiave(voce: tuple[Path, dict]):
        _, dati = voce
        return (e_notizia(dati), str(dati.get("pubblicato", "")))

    return [path for path, _ in sorted(righe, key=chiave)]

# I modelli a volte chiudono l'apertura con due parentesi invece di tre
# («<<<PAGINA x>>»): il contenuto e' intatto, e scartarlo butterebbe via una
# pagina per un refuso di punteggiatura. Si accettano due o tre.
BLOCCO = re.compile(r"<<<PAGINA\s+([a-z0-9][a-z0-9-]*)\s*>>>?(.*?)<<<FINE>>>", re.DOTALL)
STATO = ".ingest_state.json"
_PAROLE = re.compile(r"[a-z0-9]{3,}")


def _normalizza(testo: str) -> str:
    piatto = unicodedata.normalize("NFKD", testo.lower())
    return "".join(c for c in piatto if not unicodedata.combining(c))


def termini(testo: str) -> set[str]:
    return set(_PAROLE.findall(_normalizza(testo)))


@dataclass
class Esito:
    sorgente: str
    pagine: list[str] = field(default_factory=list)
    problemi: list[str] = field(default_factory=list)
    saltata: str = ""
    # Il servizio del modello non c'era: la sorgente non e' segnata come
    # fatta, e il prossimo lancio la riprende.
    passeggero: bool = False


def conta_termini(testo: str) -> dict[str, int]:
    conteggi: dict[str, int] = {}
    for parola in _PAROLE.findall(_normalizza(testo)):
        conteggi[parola] = conteggi.get(parola, 0) + 1
    return conteggi


def frequenze_corpus(testi: list[str]) -> tuple[dict[str, int], int]:
    """In quante fonti compare ogni termine.

    La rarita' va misurata sul corpus, non sui nomi delle pagine. Misurandola
    sui nomi, «glioma» e «cerebrale» risultavano rarissimi — compaiono in pochi
    titoli di pagina — mentre sono ovunque negli articoli: prendevano un peso
    enorme e trascinavano dentro pagine a caso.
    """
    df: dict[str, int] = {}
    for testo in testi:
        for parola in set(_PAROLE.findall(_normalizza(testo))):
            df[parola] = df.get(parola, 0) + 1
    return df, len(testi)


def pagine_candidate(
    voci: list[Voce],
    testo_fonte: str,
    massimo: int,
    titolo: str = "",
    df: dict[str, int] | None = None,
    n_fonti: int = 0,
    soglia_relativa: float = 0.45,
    frequenza_massima: float = 0.5,
) -> list[Voce]:
    """Quali pagine questa fonte potrebbe toccare.

    Selezione lessicale e deterministica: il modello non deve sprecare il suo
    ragionamento a scegliere file, e su un modello locale la scelta fra decine
    di voci e' proprio dove sbaglierebbe.

    Quattro segnali, tutti imparati sbagliando:

    - **rarita' nel corpus**: «terapia» e «glioma» non distinguono nulla;
    - **quante volte nella fonte**: un accenno di sfuggita non fa un tema;
    - **il titolo**: se il tema e' nel titolo, e' il tema dell'articolo;
    - **lunghezza del nome della pagina**: un nome lungo ha piu' parole e quindi
      piu' occasioni di agganciare per caso. Va normalizzato, altrimenti vincono
      sempre le voci dal nome chilometrico;
    - **parole presenti quasi ovunque**: si scartano. «glioblastoma» sta nel 98%
      delle sorgenti e «trattamento» nel 71%, e nonostante l'idf basso
      contribuivano insieme piu' di «stupp», perche' compaiono molte volte per
      documento. Il risultato e' che su una fonte sullo standard di cura
      «olio-ozonizzato» batteva «protocollo-stupp»: quel nome non c'entrava
      nulla, ma conteneva le due parole che ci sono dappertutto.
    """
    conteggi = conta_termini(testo_fonte)
    nel_titolo = termini(titolo)
    if not conteggi:
        return []

    df = df or {}
    n_fonti = max(n_fonti, 1)
    soglia_df = frequenza_massima * n_fonti

    punteggi: list[tuple[float, Voce]] = []
    for voce in voci:
        tutte = {
            k for k in termini(voce.nome) | set(_normalizza(voce.slug).split("-"))
            if len(k) >= 4
        }
        # Una parola presente in quasi ogni sorgente non distingue niente.
        # Niente ripiego: una voce fatta solo di parole presenti ovunque non
        # ha segnale lessicale, e lasciargliele userebbe proprio cio' che non
        # distingue. Meglio non selezionarla che selezionarla sempre.
        chiavi = {k for k in tutte if df.get(k, 0) <= soglia_df}
        if not chiavi:
            continue
        punteggio = 0.0
        for chiave in chiavi:
            quante = conteggi.get(chiave, 0)
            if not quante:
                continue
            idf = math.log(n_fonti / (1 + df.get(chiave, 0))) + 1.0
            if idf <= 0:
                continue
            peso = 3.0 if chiave in nel_titolo else 1.0
            punteggio += idf * (1 + math.log(quante)) * peso
        if punteggio > 0:
            punteggi.append((punteggio / math.sqrt(len(chiavi)), voce))

    if not punteggi:
        return []

    punteggi.sort(key=lambda x: (-x[0], x[1].slug))
    migliore = punteggi[0][0]
    # Non si forza il numero massimo: meglio una pagina pertinente che tre, di
    # cui due che il modello dovra' scartare.
    soglia = migliore * soglia_relativa
    return [voce for punteggio, voce in punteggi[:massimo] if punteggio >= soglia]


def sorgenti_per_voce(
    voce: Voce,
    testi: dict[str, str],
    df: dict[str, int],
    n_fonti: int,
    quante: int,
    frequenza_massima: float = 0.5,
) -> list[str]:
    """Le sorgenti che parlano di questa voce, le migliori per prime.

    E' il verso opposto di `pagine_candidate`: li' si chiede quali pagine
    toccherebbe una sorgente, qui quali sorgenti alimenterebbero una pagina.
    Serve a costruire una pagina prevista dalla mappa che nessuna sorgente ha
    mai fatto nascere — non perche' manchi il contenuto, ma perche' altre
    pagine vincevano sempre la selezione.
    """
    soglia_df = frequenza_massima * max(n_fonti, 1)
    tutte = {
        k for k in termini(voce.nome) | set(_normalizza(voce.slug).split("-"))
        if len(k) >= 4
    }
    chiavi = {k for k in tutte if df.get(k, 0) <= soglia_df}
    if not chiavi:
        return []

    punteggi = []
    for slug, testo in testi.items():
        conteggi = conta_termini(testo)
        punteggio = sum(
            (math.log(max(n_fonti, 1) / (1 + df.get(k, 0))) + 1.0)
            * (1 + math.log(conteggi[k]))
            for k in chiavi
            if conteggi.get(k)
        )
        if punteggio:
            punteggi.append((punteggio, slug))
    punteggi.sort(reverse=True)
    return [slug for _, slug in punteggi[:quante]]


def parse_pagine(risposta: str) -> tuple[list[Page], list[str]]:
    pagine: list[Page] = []
    problemi: list[str] = []

    if not risposta.strip():
        # Su un modello di ragionamento questo significa quasi sempre che il
        # budget di token e' finito prima che iniziasse a scrivere. Va detto
        # per nome: confuso con «nessun blocco», il difetto resta invisibile.
        return pagine, [
            "risposta vuota: il budget di token e' stato speso tutto nel "
            "ragionamento. Alza il limite di token del profilo della wiki "
            "(cruscotto, pagina Modello), o LLM_MAX_TOKENS nel .env."
        ]
    if risposta.strip().upper().startswith("NESSUNA"):
        return pagine, problemi

    blocchi = list(BLOCCO.finditer(risposta))
    if not blocchi:
        problemi.append("il modello non ha prodotto alcun blocco <<<PAGINA ...>>>")
        return pagine, problemi

    for match in blocchi:
        slug, corpo = match.group(1), match.group(2).strip()
        page = Page.parse(slug, corpo + "\n")
        if page is None:
            problemi.append(f"{slug}: intestazione assente o illeggibile")
            continue
        page.slug = slug
        pagine.append(page)
    return pagine, problemi


def contesto_pagine(store: WikiStore, voci: list[Voce], wiki: WikiConfig) -> str:
    parti: list[str] = []
    for voce in voci:
        famiglia = wiki.family_of(voce.tipo)
        # Le sezioni obbligatorie di QUESTA pagina, esplicite: dedurle da uno
        # schema lungo e' il primo posto dove un modello locale sbaglia.
        richieste = ", ".join(famiglia.required_sections) if famiglia else ""
        page = store.get(voce.slug)
        intestazione = (
            f"<<<PAGINA {voce.slug}>>>\n"
            f"tipo: {voce.tipo} | sezioni obbligatorie: {richieste}\n"
        )
        if page is None:
            parti.append(
                intestazione
                + f"(non esiste ancora. Nome: {voce.nome}. Argomento: {voce.descrizione})\n<<<FINE>>>"
            )
        else:
            parti.append(intestazione + f"{page.render()}\n<<<FINE>>>")
    return "\n\n".join(parti) or "(nessuna pagina pertinente: puoi non restituire nulla)"


def citazioni_perse(prima: Page, dopo: Page, indirizzi: dict[str, str]) -> list[str]:
    """Le fonti che la pagina citava nel testo e che la versione nuova non cita piu'.

    Aggiornare una pagina vuol dire aggiungere cio' che la fonte nuova porta,
    non riscriverla da capo. Alla prima prova sugli articoli di novembre 2026
    il modello ha restituito «Glioblastoma Navigator» e «Speranza e
    Coraggio» con il pezzo nuovo dentro e un'intera sezione in meno: i 23
    professionisti formati, i 20 specialisti attivi, la versione di settembre
    2025, con le loro citazioni. Le fonti restavano elencate in «Per
    approfondire» — che compone il codice — e quindi a guardare la pagina non
    mancava niente.

    Il criterio e' il collegamento, non la frase: due frasi con la stessa
    fonte fuse in una vanno bene, una fonte che sparisce dal testo no. Non si
    confronta «Per approfondire», perche' lo riscrive il codice e
    nasconderebbe proprio la perdita.
    """

    def citati(page: Page) -> set[str]:
        return {
            url.rstrip("/")
            for sezione in page.sezioni
            if sezione.titolo.lower() != "per approfondire"
            for _, url in sezione.links()
        }

    prima_c, dopo_c = citati(prima), citati(dopo)
    perse = []
    for slug in prima.fonti:
        url = indirizzi.get(slug, "").rstrip("/")
        if url and url in prima_c and url not in dopo_c:
            perse.append(f"le citazioni di {slug}")

    # Una fonte citata in tre sezioni puo' perderne due e restare viva nella
    # terza: guardando le fonti una per una non manca niente. Alla seconda
    # prova il Navigator e' passato cosi', senza «Stato attuale» e senza «Come
    # e' cambiato nel tempo» — e con loro «la piattaforma e' totalmente
    # gratuita». Una sezione che c'era, con delle citazioni, non sparisce.
    dopo_titoli = {s.titolo.lower() for s in dopo.sezioni}
    for sezione in prima.sezioni:
        if sezione.titolo.lower() in ("per approfondire", "collegate"):
            continue
        if sezione.links() and sezione.titolo.lower() not in dopo_titoli:
            perse.append(f"la sezione «{sezione.titolo}»")
    return perse


def pota_sezioni_non_citate(page: Page, wiki: WikiConfig) -> list[str]:
    """Toglie le sezioni facoltative di contenuto rimaste senza citazione.

    «Come e' cambiato nel tempo» esiste solo quando una fonte piu' recente ne
    supera una precedente, e al primo ingest quel caso non c'e'. Il modello la
    crea lo stesso e la lascia vuota. Scartarla non perde nulla — non conteneva
    alcuna affermazione sostenuta da una fonte — mentre rifiutare l'intera
    pagina perderebbe il lavoro buono che c'e' accanto.
    """
    famiglia = wiki.family_of(page.tipo)
    if famiglia is None:
        return []
    potate: list[str] = []
    tenute = []
    for sezione in page.sezioni:
        facoltativa = sezione.titolo in famiglia.optional_sections
        di_contenuto = sezione.titolo in famiglia.content_sections
        if facoltativa and di_contenuto and not sezione.links():
            potate.append(sezione.titolo)
            continue
        tenute.append(sezione)
    page.sezioni = tenute
    return potate


class Ingest:
    def __init__(
        self,
        wiki: WikiConfig,
        checker: Checker,
        sources: SourceStore,
        voci: list[Voce],
        completa,
        max_pagine: int = 3,
        conferma=None,
        df: dict[str, int] | None = None,
        n_fonti: int = 0,
    ) -> None:
        self.wiki = wiki
        self.store = WikiStore(wiki)
        self.checker = checker
        self.sources = sources
        self.voci = voci
        self.completa = completa
        self.max_pagine = max_pagine
        self.df = df or {}
        self.n_fonti = n_fonti
        # Sa gli indirizzi veri delle sorgenti: e' quello che permette di
        # rimettere in rotta un collegamento ricopiato male invece di
        # buttare via la pagina.
        self.riparatore: Riparatore | None = None
        # sorgente -> pagina, per le nature in cui la mappatura non e' un
        # giudizio ma un dato: una storia e' la sua pagina.
        self.pagina_per_sorgente: dict[str, str] = {}
        # Quando si vuole costruire UNA pagina da sorgenti scelte a mano, la
        # selezione lessicale e' lo strumento sbagliato: su una fonte che parla
        # dello standard di cura e nomina MGMT ventiquattro volte, «mgmt» vince
        # su «stupp» e ha ragione. La pagina si fissa.
        self.pagina_forzata: str | None = None
        self._schede: dict[str, tuple[str, str, str]] | None = None
        # Chiamata prima di scrivere ogni pagina. Sul primo lotto e' attiva:
        # e' l'unico modo per capire se lo schema regge prima di replicarlo
        # su tutto.
        self.conferma = conferma or (lambda page, esistente: True)

    @property
    def host_sito(self) -> str:
        """L'host del sito, gia' normalizzato dal riparatore."""
        return self.riparatore.host if self.riparatore else ""

    # ---------- stato ----------

    @property
    def _stato_path(self) -> Path:
        return self.wiki.pages_dir.parent / STATO

    def fatte(self) -> set[str]:
        if self._stato_path.exists():
            return set(json.loads(self._stato_path.read_text(encoding="utf-8")).get("fatte", []))
        return set()

    def dimentica(self, slugs: set[str]) -> None:
        rimaste = self.fatte() - slugs
        self._stato_path.parent.mkdir(parents=True, exist_ok=True)
        self._stato_path.write_text(
            json.dumps({"fatte": sorted(rimaste)}, indent=2), encoding="utf-8"
        )

    def _non_riuscita(self, esito: Esito, path: Path, exc: LLMError, dry_run: bool) -> Esito:
        """Il modello non ha dato una risposta da leggere.

        Se il servizio non c'era — irraggiungibile, in ritardo, un 5xx, la
        quota — la sorgente non si segna come fatta: segnarla la faceva
        sparire dalla wiki, perche' il lancio dopo la saltava. Il 25 novembre
        2026 un gateway giu' ne ha perse dodici su ottanta cosi'. Un errore
        che dice qualcosa della richiesta, invece, si ripeterebbe uguale: la
        sorgente si segna, e resta nel registro.
        """
        esito.passeggero = exc.passeggero
        if dry_run:
            return esito
        nota = str(exc) + ("\n(il servizio non ha risposto: si riprende al prossimo lancio)" if exc.passeggero else "")
        self.store.log("ingest", path.stem, [], note=nota)
        if not exc.passeggero:
            self.segna_fatta(path.stem)
        return esito

    def segna_fatta(self, slug: str) -> None:
        fatte = self.fatte() | {slug}
        self._stato_path.parent.mkdir(parents=True, exist_ok=True)
        self._stato_path.write_text(
            json.dumps({"fatte": sorted(fatte)}, indent=2), encoding="utf-8"
        )

    def _elenco_pagine(self, testo: str, titolo: str) -> str:
        """Le pagine esistenti piu' pertinenti a questa fonte.

        Senza un elenco il modello non puo' collegare nulla: vede solo le
        candidate e non sa cosa altro c'e'. Ma passarle tutte fa crescere il
        prompt insieme alla wiki, e con esso il tempo di ogni sorgente. Si
        passano le piu' vicine al testo: sono quelle a cui ha senso rimandare.
        """
        esistenti = self.store.slugs
        candidate = [v for v in self.voci if v.slug in esistenti]
        scelte = pagine_candidate(
            candidate, testo, self.wiki.pagine_nell_elenco, titolo=titolo,
            df=self.df, n_fonti=self.n_fonti, soglia_relativa=0.0,
        )
        if not scelte:
            scelte = candidate[: self.wiki.pagine_nell_elenco]
        voci = [f"[[{v.slug}]] {v.nome}" for v in scelte]
        return "\n".join(voci) or "(nessuna: sei la prima pagina)"

    # ---------- un passo ----------

    def _scheda_fonti(self) -> dict[str, tuple[str, str, str]]:
        if self._schede is None:
            self._schede = {
                str(dati.get("slug", path.stem)): (
                    str(dati.get("titolo", path.stem)),
                    str(dati.get("url", "")),
                    str(dati.get("pubblicato", ""))[:4],
                )
                for path, dati in self.sources.all_frontmatter()
            }
        return self._schede

    def componi_per_approfondire(self, page: Page) -> None:
        """Riscrive «Per approfondire» dalle fonti della pagina.

        E' l'elenco delle sorgenti da cui la pagina e' fatta: titolo,
        indirizzo e anno. Nessuno di quei tre dati e' un giudizio, e il codice
        li ha tutti — chiederli al modello significa solo dargli occasione di
        troncare un indirizzo o di saltare la sezione, che e' quello che fa.
        """
        schede = self._scheda_fonti()
        righe = []
        for slug in sorted(page.fonti, key=lambda s: schede.get(s, ("", "", ""))[2]):
            titolo, url, anno = schede.get(slug, (slug, "", ""))
            if not url:
                continue
            pulito = titolo.replace("[", "").replace("]", "")
            righe.append(f"- [{pulito}]({url})" + (f" — {anno}" if anno else ""))
        if not righe:
            return
        sezione = page.section("Per approfondire")
        if sezione is None:
            page.sezioni.append(Section("Per approfondire", "\n".join(righe)))
        else:
            sezione.corpo = "\n".join(righe)

    def una_sorgente(self, path: Path, dry_run: bool = False) -> Esito:
        dati = self.sources.read_frontmatter(path) or {}
        testo = self.sources.body(path)
        esito = Esito(sorgente=path.stem)

        titolo = str(dati.get("titolo", "")).replace("]", "").replace("[", "")
        citazione = f"([{titolo}]({dati.get('url', '')}), {str(dati.get('pubblicato', ''))[:4]})"
        schema = self.wiki.schema_file.read_text(encoding="utf-8")
        oggi = date.today().isoformat()
        opera = self.wiki.redazione.opera or OPERA_NEUTRA

        racconto = self.pagina_per_sorgente.get(path.stem)
        if racconto is not None:
            # Una storia non si fonde con le altre storie: la sua pagina e'
            # gia' decisa, e cercarne di pertinenti fra le centinaia della
            # wiki sarebbe l'operazione sbagliata, oltre che costosa.
            voce = next((v for v in self.voci if v.slug == racconto), None)
            if voce is None:
                esito.saltata = f"la mappa non ha la voce {racconto}"
                return esito
            candidate = [voce]
            esistente = self.store.get(voce.slug)
            # Le sezioni obbligatorie le dice lo schema, e il codice le
            # conosce: lasciarle dedurre dalla prosa significa vederle
            # indovinare, ed e' cosi' che le pagine istituzionali finivano
            # scartate per una sezione «In dettaglio» mai scritta.
            famiglia = self.wiki.family_of(voce.tipo)
            richieste = list(famiglia.required_sections) if famiglia else []
            traccia = famiglia.traccia_sezioni if famiglia else {}
            indicazioni = famiglia.redazione if famiglia else ""

            if voce.tipo in self.wiki.tipi_con("cita_una_volta"):
                # Un numero bimestrale non e' un racconto: e' un elenco di
                # studi distinti, e cio' che va conservato sono le singole
                # notizie con i loro numeri e i loro collegamenti.
                candidate = [voce]
                sistema = NUMERO_SISTEMA.format(
                    opera=opera,
                    indicazioni=indicazioni or NUMERO_NEUTRO,
                    slug=voce.slug, nome=voce.nome, tipo=voce.tipo, oggi=oggi,
                    scheletro=scheletro(richieste, traccia),
                )
                utente = NUMERO_UTENTE.format(
                    titolo=dati.get("titolo", ""),
                    data=dati.get("pubblicato", ""),
                    citazione=citazione,
                    testo=testo,
                )
            else:
                sistema = DA_SORGENTE_SISTEMA.format(
                    opera=opera,
                    schema=schema,
                    indicazioni=indicazioni,
                    oggi=oggi,
                    slug=voce.slug,
                    tipo=voce.tipo,
                    sezioni="\n".join(f"- «{s}»" for s in richieste),
                    scheletro=scheletro(richieste, traccia),
                )
                utente = DA_SORGENTE_UTENTE.format(
                    titolo=dati.get("titolo", ""),
                    data=dati.get("pubblicato", ""),
                    citazione=citazione,
                    testo=testo,
                    slug=voce.slug,
                    tipo=voce.tipo,
                    pagina=(
                        esistente.render() if esistente
                        else "(la pagina non esiste ancora: scrivila da zero)"
                    ),
                    elenco=self._elenco_pagine(testo, str(dati.get("titolo", ""))),
                )
        else:
            if self.pagina_forzata:
                voce = next(
                    (v for v in self.voci if v.slug == self.pagina_forzata), None
                )
                if voce is None:
                    esito.saltata = f"la mappa non ha la voce {self.pagina_forzata}"
                    return esito
                candidate = [voce]
            else:
                candidate = pagine_candidate(
                    self.voci, testo, self.max_pagine,
                    titolo=str(dati.get("titolo", "")),
                    df=self.df, n_fonti=self.n_fonti,
                    frequenza_massima=self.wiki.frequenza_massima_chiave,
                )
            if not candidate:
                esito.saltata = "nessuna pagina pertinente nella mappa"
                return esito
            regole = self.wiki.redazione.regole
            sistema = REDAZIONE_SISTEMA.format(
                opera=opera, schema=schema, oggi=oggi,
                regole=f"{regole}\n" if regole else "",
            )
            utente = REDAZIONE_UTENTE.format(
                titolo=dati.get("titolo", ""),
                data=dati.get("pubblicato", ""),
                citazione=citazione,
                testo=testo,
                pagine=contesto_pagine(self.store, candidate, self.wiki),
                elenco=self._elenco_pagine(testo, str(dati.get("titolo", ""))),
            )

        try:
            risposta = self.completa(sistema, utente)
        except LLMError as exc:
            esito.problemi.append(f"[{exc.code}] {exc}")
            return self._non_riuscita(esito, path, exc, dry_run)
        pagine, problemi = parse_pagine(risposta)

        # Il modello e' incostante: la stessa sorgente, con lo stesso prompt,
        # a volte restituisce NESSUNA e a volte una pagina completa. Su 215
        # sorgenti quella varianza significa decine di articoli che non
        # entrano mai nella wiki. Un secondo tentativo la riduce; se anche il
        # secondo dice NESSUNA, si prende per buona.
        if not pagine and not problemi:
            esito.problemi.append("nessuna pagina al primo tentativo, riprovo")
            try:
                risposta = self.completa(sistema, utente)
            except LLMError as exc:
                esito.problemi[-1] = f"[{exc.code}] {exc}"
                if exc.passeggero:
                    return self._non_riuscita(esito, path, exc, dry_run)
                risposta = ""
            pagine, problemi = parse_pagine(risposta)
            if not pagine and not problemi:
                esito.problemi[-1] = "nessuna pagina cambiata (confermato al secondo tentativo)"
            else:
                esito.problemi.pop()

        esito.problemi.extend(problemi)

        if problemi and not dry_run:
            # Senza la risposta grezza il difetto non e' diagnosticabile e si
            # finisce a tirare a indovinare sul prompt.
            fallite = self.wiki.pages_dir.parent / "fallite"
            fallite.mkdir(parents=True, exist_ok=True)
            (fallite / f"{path.stem}.txt").write_text(risposta, encoding="utf-8")

        if racconto is not None and len(pagine) == 1:
            # Per un racconto la pagina di destinazione e' una sola e il codice
            # sa quale: lo slug e' nel prompt. Se il modello lo ricopia
            # storpiato — «gliobastoma» per «glioblastoma» — la pagina viene
            # scartata come fuori mappa, e una storia si perde per un refuso
            # su un dato che non era suo da decidere.
            if pagine[0].slug != racconto:
                esito.problemi.append(
                    f"slug ricopiato male dal modello ({pagine[0].slug}), corretto"
                )
                pagine[0].slug = racconto

        slugs_previsti = {v.slug for v in candidate}
        esistenti = self.store.slugs
        for page in pagine:
            if page.slug not in slugs_previsti:
                # Una pagina fuori dalla mappa non e' un errore fatale, ma non
                # deve entrare di nascosto: la mappa e' stata approvata.
                esito.problemi.append(f"{page.slug}: pagina fuori dalla mappa, ignorata")
                continue
            # Anche il tipo lo decide il codice. E' scritto nella mappa, che
            # e' stata approvata, quindi non e' un giudizio del modello: e
            # infatti il modello ogni tanto lo scrive «testimianza», e la
            # pagina finisce scartata per un refuso su un dato gia' noto.
            voce = next((v for v in candidate if v.slug == page.slug), None)
            if voce is not None and page.tipo != voce.tipo:
                page.tipo = voce.tipo

            # La provenienza la decide il codice: le fonti gia' dichiarate
            # sulla pagina, piu' quella appena ingerita.
            precedente = self.store.get(page.slug)
            fonti = list(precedente.fonti) if precedente else []
            if path.stem not in fonti:
                fonti.append(path.stem)
            page.fonti = fonti
            self.componi_per_approfondire(page)

            if self.riparatore is not None:
                for sezione in page.sezioni:
                    sezione.corpo, riparati, _ = self.riparatore.ripara_testo(
                        sezione.corpo, page.slug
                    )
                    for r in riparati:
                        esito.problemi.append(
                            f"{page.slug}: riparato un indirizzo storpiato ({r.prima})"
                        )

            famiglia_pagina = self.wiki.family_of(page.tipo)
            fidati = set(famiglia_pagina.fonte_esterna_ammessa) if famiglia_pagina else set()
            if fidati:
                for url in pota_esterni(page, self.host_sito, fidati):
                    esito.problemi.append(
                        f"{page.slug}: tolto il collegamento a un dominio non "
                        f"fidato ({url[:70]})"
                    )

            for titolo in pota_sezioni_non_citate(page, self.wiki):
                esito.problemi.append(f"{page.slug}: rimossa «{titolo}», senza citazioni")
            trovati = self.checker.check_page(page, esistenti | slugs_previsti)
            gravi = [f for f in trovati if f.livello == ERRORE]
            if gravi:
                esito.problemi.extend(str(f) for f in gravi)
                continue
            if precedente is not None:
                indirizzi = {s: url for s, (_, url, _) in self._scheda_fonti().items()}
                perse = citazioni_perse(precedente, page, indirizzi)
                if perse:
                    esito.problemi.append(
                        f"{page.slug}: scrittura rifiutata, toglieva "
                        f"{'; '.join(perse)}"
                    )
                    continue
            if not self.conferma(page, self.store.get(page.slug)):
                esito.problemi.append(f"{page.slug}: scrittura rifiutata")
                continue
            self.store.write(page, dry_run=dry_run)
            esito.pagine.append(page.slug)

        if not dry_run:
            self.store.log("ingest", path.stem, esito.pagine,
                           note="\n".join(esito.problemi) if esito.problemi else "")
            self.segna_fatta(path.stem)
        return esito
