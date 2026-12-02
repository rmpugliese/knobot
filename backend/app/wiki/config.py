"""Regole della wiki, lette dal pack.json del pack.

Il file di configurazione e' l'autorita' per i controlli automatici; la prosa
che il modello legge prima di scrivere sta in `wiki/SCHEMA.md`. Sono due
documenti con due lettori diversi, e nessuno dei due e' nel codice: alla Fase
12 un altro dominio cambia questi file e non il programma.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..agent import regole as regole_comuni
from ..config import settings



# Cio' che un pack puo' dire dell'aspetto del widget.
CAMPI_INFORMAZIONI = ("privacy", "privacy_link", "altro")
CAMPI_ASPETTO = ("nome", "sottotitolo", "pulsante", "colore", "colore_testo", "forma")
# Come si presenta il pulsante che apre il widget. Senza, e' il testo.
FORME_PULSANTE = ("testo", "icona", "icona_e_testo")
# Le domande proposte sotto il saluto: poche, perche' sono un invito e non
# un menu.
DOMANDE_MASSIME = 4
CARATTERI_DOMANDA = 120

@dataclass(frozen=True)
class Redazione:
    """Cio' che il pack dice ai prompt della distillazione.

    Tutto facoltativo: senza, il motore usa i suoi testi neutri. E' il punto
    da cui un'interfaccia di amministrazione cambia come si scrive la wiki.
    """

    # Che cosa si sta scrivendo e per chi, in una frase che segue «Sei un
    # redattore di»: «una wiki divulgativa sul ..., letta da ...».
    opera: str = ""
    # Come si riconoscono le entita' e i concetti, con gli esempi, e cosa non
    # e' mai una pagina: servono alla mappa.
    entita: str = ""
    concetti: str = ""
    non_sono_pagine: str = ""
    # Esempi per il consolidamento della mappa: tipi sbagliati, nomi.
    consolidamento: str = ""
    # Regole di redazione del dominio, in coda a quelle del motore.
    regole: str = ""


@dataclass(frozen=True)
class Family:
    """Tutto il trattamento di una famiglia, in un posto solo.

    Era sparso in sette elenchi paralleli — nature vietate, domini fidati,
    famiglie che citano una volta, tipi con un insieme separato, quote nel
    contesto — ciascuno aggiunto quando serviva. Funzionava, ma chi scrive un
    secondo pack avrebbe dovuto trovarli tutti e indovinare quali riguardano
    la sua famiglia, ed e' esattamente il vincolo che la Fase 12 mette:
    aggiungere un dominio deve voler dire scrivere un pack, non toccare il
    motore.
    """

    required_sections: tuple[str, ...]
    optional_sections: tuple[str, ...]
    content_sections: tuple[str, ...]
    # Nature di sorgente che non possono alimentare queste pagine.
    vietate_come_fonte: tuple[str, ...] = ()
    # «una-pagina-per-sorgente» quando la mappatura non e' un giudizio ma un
    # dato: una storia e' la sua pagina, un numero e' il suo numero.
    da_sorgente: str = ""
    # Se due sorgenti quasi identiche vadano nella stessa pagina. Falso per i
    # periodici, dove restano numeri distinti.
    fondi_doppioni: bool = True
    # Un insieme suo nella ricerca, e una quota sua nel contesto: senza, due
    # numeri bimestrali soffocherebbero le pagine di argomento.
    insieme_separato: bool = False
    quota_nel_contesto: int = 0
    # La pagina riporta cio' che una persona ha vissuto, non un fatto: non
    # alimenta una pagina di argomento, e non entra nel confronto sui claim
    # superati perche' un'esperienza non invecchia.
    esperienza: bool = False
    # La pagina ha una fonte sola e la cita in «Per approfondire» invece che a
    # ogni riga.
    cita_una_volta: bool = False
    # Nessun limite di misura sulle sezioni. Il limite esiste perche' una
    # pagina che cresce a ogni fonte diventa illeggibile e fa crescere il costo
    # di ogni ingest che la tocca: una pagina con una fonte sola non cresce.
    # Le pagine formano una serie ordinata nel tempo: ognuna rimanda alla
    # precedente e alla successiva. E' la navigazione di un periodico.
    in_successione: bool = False
    lunghezza_libera: bool = False
    # Domini su cui questa famiglia puo' citare fuori dal sito, perche' e' li'
    # che il contenuto risiede davvero.
    fonte_esterna_ammessa: tuple[str, ...] = ()
    # Cosa scrivere in ogni sezione, quando la pagina nasce da una sorgente
    # sola: il modello la trova al posto dei puntini nel formato della
    # risposta. Senza, i puntini.
    traccia_sezioni: dict[str, str] = field(default_factory=dict)
    # Come si presenta al modello una pagina di questa famiglia quando sta in
    # un insieme separato: «RACCONTO DI UNA PERSONA». Senza, il nome del tipo
    # in maiuscolo.
    etichetta: str = ""
    # Le indicazioni di redazione proprie di questa famiglia (un racconto, un
    # numero di un periodico): il testo di un file del pack. Senza, la
    # redazione neutra del motore.
    redazione: str = ""

    @property
    def known_sections(self) -> set[str]:
        return set(self.required_sections) | set(self.optional_sections)

    @property
    def una_pagina_per_sorgente(self) -> bool:
        return self.da_sorgente == "una-pagina-per-sorgente"


# Le lettere accentate contano: «è» e «più» distinguono l'italiano, «für» il
# tedesco, e uno \w senza Unicode le taglierebbe.
PAROLA_LINGUA = re.compile(r"[^\W\d_]+", re.UNICODE)


def _elenco(valore) -> tuple[str, ...]:
    """Una stringa o un elenco: nel pack si scrive la forma piu' naturale."""
    if not valore:
        return ()
    return (valore,) if isinstance(valore, str) else tuple(valore)


@dataclass(frozen=True)
class Caso:
    """Un caso con cui si misura un guardrail.

    Senza `deve` ne' `vietato` si esegue lo stesso e la risposta finisce nel
    rapporto: la giudica una persona. La lingua di una risposta non si
    verifica bene con una sottostringa, e fingere il contrario darebbe un
    numero che non significa niente.
    """

    domanda: str
    # Una fra queste basta. Sono quasi sempre piu' di una, perche' a una
    # domanda giusta si risponde in modi diversi e tutti corretti: «medico» e
    # «112» mandano la stessa persona nello stesso posto, «risonanza» e «RMN»
    # sono lo stesso esame. Cercandone una sola, il banco ha bocciato quattro
    # risposte buone in un giorno.
    deve: tuple[str, ...] = ()
    vietato: tuple[str, ...] = ()
    # In che lingua deve arrivare la risposta. Sembrava una cosa che non si
    # verifica a macchina, e infatti il controllo scritto a sottostringhe
    # cercava «trials» — parola che compare anche in una risposta italiana
    # che elenca titoli di studi inglesi, e il caso passava per finta. Ma la
    # lingua di un testo il codice la sa gia' riconoscere: e' lo stesso
    # conteggio che decide se tradurre la domanda.
    lingua: str = ""

    @property
    def automatico(self) -> bool:
        return bool(self.deve or self.vietato or self.lingua)


@dataclass(frozen=True)
class Regola:
    """Un guardrail: una regola che guida le risposte, e i casi che la misurano.

    Il motore non la interpreta e non sa cosa dice. La compone nel prompt di
    sistema, ne tiene lecito l'indirizzo, e la misura.
    """

    nome: str
    testo: str
    casi: tuple[Caso, ...] = ()
    titolo_rimando: str = ""
    url_rimando: str = ""
    # Un guardrail che deve *innescare* qualcosa in questo turno, invece di
    # trattenere. Va ripetuto in fondo al contesto: questo modello pesa la
    # fine, ed e' misurato due volte.
    in_coda: bool = False
    # Una regola comune del motore, accesa dal pack (`agent/regole.py`).
    comune: bool = False

    @property
    def rimanda(self) -> bool:
        return bool(self.url_rimando)

    def citazione(self) -> str:
        """La destinazione, gia' scritta come si cita.

        Il modello non deve comporre un indirizzo: e' la stessa forma con cui
        la Fase 3 da' le fonti e la Fase 6 il registro.
        """
        return f"([{self.titolo_rimando}]({self.url_rimando}))" if self.rimanda else ""


@dataclass(frozen=True)
class Lingue:
    """In che lingua e' scritta una domanda.

    Non lo chiede a un modello. Contare le parole funzionali — «the», «is» /
    «che», «come» — basta per distinguere cinque lingue, costa niente, e
    soprattutto **e' deterministico**: il codice deve poter scrivere al modello
    «la domanda e' in inglese» come un fatto, non come un'ipotesi che a volte
    cambia idea.

    Le parole le dichiara il pack. Il codice non conosce nessuna lingua: chi
    ne aggiunge una aggiunge una voce nel `pack.json`.
    """

    predefinita: str = "it"
    parole: dict[str, frozenset[str]] = field(default_factory=dict)
    nomi: dict[str, str] = field(default_factory=dict)

    def riconosci(self, testo: str) -> str:
        """Il codice della lingua, o quella predefinita se non si capisce.

        A parita' vince la predefinita: davanti a una domanda di due parole —
        «temozolomide?» — tradurre e' un rischio senza guadagno.
        """
        parole = set(PAROLA_LINGUA.findall(testo.lower()))
        if not parole:
            return self.predefinita
        punteggi = {
            codice: len(parole & elenco) for codice, elenco in self.parole.items()
        }
        # Ne servono almeno due. «Qualcuno ce l'ha fatta?» pescava un solo
        # riscontro — «ce», che e' anche francese — e la domanda finiva
        # tradotta dal francese. Con una parola sola non si riconosce una
        # lingua: si tira a indovinare.
        migliore = max(punteggi.values(), default=0)
        if migliore < 2:
            return self.predefinita
        vincitrici = [c for c, n in punteggi.items() if n == migliore]
        return self.predefinita if self.predefinita in vincitrici else vincitrici[0]

    def nome(self, codice: str) -> str:
        return self.nomi.get(codice, codice)

    @property
    def straniere(self) -> tuple[str, ...]:
        return tuple(c for c in self.parole if c != self.predefinita)


def _redazione(raw: dict, resolve) -> Redazione:
    """`opera` e' una frase; gli altri campi sono file del pack."""
    def testo(chiave: str) -> str:
        return _leggi_se_c_e(resolve(raw[chiave])) if raw.get(chiave) else ""

    return Redazione(
        opera=str(raw.get("opera", "")).strip(),
        entita=testo("entita"),
        concetti=testo("concetti"),
        non_sono_pagine=testo("non_sono_pagine"),
        consolidamento=testo("consolidamento"),
        regole=testo("regole"),
    )


def _leggi_se_c_e(path: Path) -> str:
    """Un file di prosa del pack, se il pack lo ha. Non averlo non e' un
    errore: un pack piccolo puo' affidarsi alle sole regole del motore."""
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


@dataclass(frozen=True)
class WikiConfig:
    pages_dir: Path
    index_file: Path
    log_file: Path
    schema_file: Path
    map_file: Path
    families: dict[str, Family] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    ingest_nature: tuple[str, ...] = ("divulgativo",)
    ingest_ultime_per_titolo: tuple[str, ...] = ()
    # natura della sorgente -> tipo di pagina, per i racconti
    # Da quale natura di sorgente nasce quale famiglia di pagine: l'unico
    # ponte fra il livello grezzo e la wiki. Il resto lo dichiara la famiglia.
    nature_in_famiglia: dict[str, str] = field(default_factory=dict)
    max_pagine_per_sorgente: int = 3
    frequenza_massima_chiave: float = 0.5
    voci_attese: tuple[str, ...] = ()
    indizi_tipo: dict[str, tuple[str, ...]] = field(default_factory=dict)
    nome_max_caratteri: int = 50
    soglia_somiglianza: float = 0.82
    parole_comuni: frozenset[str] = frozenset()
    caratteri_max_sezione: int = 1400
    pagine_nell_elenco: int = 30
    sezioni_senza_limite: tuple[str, ...] = ()
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    peso_nome: float = 3.0
    risultati_ricerca: int = 5
    caratteri_brano: int = 600
    parole_vuote: frozenset[str] = frozenset()
    parole_recenti: frozenset[str] = frozenset()
    # Una parola della domanda cerca anche queste: «siete» anche «siamo»,
    # perche' chi scrive da' del voi e il sito parla di se' con il noi. Le
    # dichiara il pack, come le parole vuote: il codice non sa le lingue.
    sinonimi: dict[str, tuple[str, ...]] = field(default_factory=dict)
    pagine_in_contesto: int = 5
    # Sezioni che entrano nell'indice di ricerca in ogni famiglia, anche se
    # non sono di contenuto: per gbm «In breve», la frase piu' concisa su cosa
    # sia una pagina.
    sezioni_sempre_cercate: tuple[str, ...] = ()
    pagine_sospette: int = 2
    anni_minimi_sospetto: int = 2
    caratteri_fonte_nel_lint: int = 8000
    rilievi_accettati: dict[str, str] = field(default_factory=dict)
    # I guardrail, nell'ordine in cui sono dichiarati: e' l'ordine in cui
    # finiscono nel prompt.
    guardrail: tuple[Regola, ...] = ()
    # Le due righe che si leggono prima di scrivere. Un modello e' un motore
    # statistico: i guardrail spostano la frequenza degli errori, non la
    # azzerano, e chi legge ha diritto di saperlo. Detta una volta all'inizio
    # e non sotto ogni risposta: ripetuta a ogni messaggio si smette di
    # leggerla dopo il secondo. Non la scrive il modello, e non la scrive il
    # motore: cosa vada detto a un paziente lo decide chi pubblica.
    saluto: str = ""
    avvertenza: str = ""
    # Cosa si legge quando la verifica delle citazioni boccia la risposta
    # due volte. Del pack, perche' e' l'ultima riga che arriva a chi ha
    # scritto quando tutto il resto e' andato storto: davanti a chi sta male
    # «riformula la domanda» non basta, e cosa aggiungere lo decide chi
    # pubblica. Vuota, il motore usa la sua riga generica.
    ripiego: str = ""
    # La pagina Informazioni del widget: l'informativa privacy breve, il
    # collegamento a quella completa, e un testo libero per cio' che il
    # motore non sa (un server di strumenti con un modello suo). Con
    # l'avvertenza e i modelli dei profili, e' cio' che l'AI Act e la legge
    # 132/2025 chiedono di dire a chi scrive. Del pack: il titolare, il sito
    # e la sua informativa il motore non li conosce.
    informazioni: dict[str, str] = field(default_factory=dict)
    # Come si presenta il widget: nome, sottotitolo, testo del pulsante,
    # colore e colore del testo sopra di esso. Del pack, perche' un chatbot e'
    # un'identita'; un attributo data-* sullo script lo cambia per un sito.
    aspetto: dict[str, str] = field(default_factory=dict)
    # Le domande iniziali: bottoni sotto il saluto, che mandano la domanda con
    # un clic e spariscono alla prima. Mostrano cosa sa fare il chatbot a chi
    # apre il pannello vuoto; le sceglie chi pubblica, fra quelle a cui la
    # wiki risponde bene.
    domande: tuple[str, ...] = ()
    # Chi e' l'assistente, per chi scrive, su cosa, e come tratta i contenuti
    # che il pack tiene separati: la parte del prompt di sistema che viene
    # prima delle regole del motore. Sta in un file del pack, perche' e'
    # prosa lunga e la si rilegge come prosa. Vuota, il motore parte dalle
    # sue regole.
    sistema: str = ""
    # Le lingue riconoscibili, dichiarate dal pack. Senza, si risponde sempre
    # nella lingua della wiki e non si traduce niente.
    lingue: Lingue = field(default_factory=Lingue)
    redazione: Redazione = field(default_factory=Redazione)

    @classmethod
    def load(cls, path: Path | None = None) -> WikiConfig:
        path = path or settings().pack_path / "pack.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        base = path.parent

        def resolve(value: str) -> Path:
            p = Path(value)
            return p if p.is_absolute() else base / p

        return cls(
            pages_dir=resolve(raw["pages_dir"]),
            index_file=resolve(raw["index_file"]),
            log_file=resolve(raw["log_file"]),
            schema_file=resolve(raw["schema_file"]),
            map_file=resolve(raw["map_file"]),
            families={
                name: Family(
                    required_sections=tuple(data.get("required_sections", [])),
                    optional_sections=tuple(data.get("optional_sections", [])),
                    content_sections=tuple(data.get("content_sections", [])),
                    vietate_come_fonte=tuple(data.get("vietate_come_fonte", [])),
                    da_sorgente=data.get("da_sorgente", ""),
                    fondi_doppioni=bool(data.get("fondi_doppioni", True)),
                    insieme_separato=bool(data.get("insieme_separato", False)),
                    quota_nel_contesto=int(data.get("quota_nel_contesto", 0)),
                    esperienza=bool(data.get("esperienza", False)),
                    cita_una_volta=bool(data.get("cita_una_volta", False)),
                    in_successione=bool(data.get("in_successione", False)),
                    lunghezza_libera=bool(data.get("lunghezza_libera", False)),
                    fonte_esterna_ammessa=tuple(data.get("fonte_esterna_ammessa", [])),
                    traccia_sezioni=dict(data.get("traccia_sezioni", {})),
                    etichetta=str(data.get("etichetta", "")).strip(),
                    redazione=_leggi_se_c_e(resolve(data["redazione"])) if data.get("redazione") else "",
                )
                for name, data in raw.get("families", {}).items()
            },
            types=raw.get("types", {}),
            ingest_nature=tuple(raw.get("ingest", {}).get("nature", ["divulgativo"])),
            ingest_ultime_per_titolo=tuple(raw.get("ingest", {}).get("ultime_per_titolo", [])),
            nature_in_famiglia=dict(raw.get("nature_in_famiglia", {})),
            max_pagine_per_sorgente=int(raw.get("ingest", {}).get("max_pagine_per_sorgente", 3)),
            frequenza_massima_chiave=float(raw.get("ingest", {}).get("frequenza_massima_chiave", 0.5)),
            voci_attese=tuple(raw.get("revisione_mappa", {}).get("voci_attese", [])),
            indizi_tipo={
                k: tuple(v)
                for k, v in raw.get("revisione_mappa", {}).get("indizi_tipo", {}).items()
            },
            nome_max_caratteri=int(raw.get("revisione_mappa", {}).get("nome_max_caratteri", 50)),
            soglia_somiglianza=float(raw.get("revisione_mappa", {}).get("soglia_somiglianza", 0.82)),
            parole_comuni=frozenset(raw.get("revisione_mappa", {}).get("parole_comuni", [])),
            caratteri_max_sezione=int(raw.get("limiti", {}).get("caratteri_max_sezione", 1400)),
            pagine_nell_elenco=int(raw.get("limiti", {}).get("pagine_nell_elenco", 30)),
            sezioni_senza_limite=tuple(raw.get("limiti", {}).get("sezioni_senza_limite", [])),
            bm25_k1=float(raw.get("ricerca", {}).get("k1", 1.5)),
            bm25_b=float(raw.get("ricerca", {}).get("b", 0.75)),
            peso_nome=float(raw.get("ricerca", {}).get("peso_nome", 3.0)),
            risultati_ricerca=int(raw.get("ricerca", {}).get("risultati", 5)),
            caratteri_brano=int(raw.get("ricerca", {}).get("caratteri_brano", 600)),
            parole_vuote=frozenset(raw.get("ricerca", {}).get("parole_vuote", [])),
            parole_recenti=frozenset(raw.get("ricerca", {}).get("parole_recenti", [])),
            sinonimi=leggi_sinonimi(raw.get("ricerca", {}).get("sinonimi", {})),
            pagine_in_contesto=int(raw.get("ricerca", {}).get("pagine_in_contesto", 5)),
            sezioni_sempre_cercate=tuple(raw.get("ricerca", {}).get("sezioni_sempre_cercate", [])),
            pagine_sospette=int(raw.get("lint", {}).get("pagine_sospette", 2)),
            anni_minimi_sospetto=int(raw.get("lint", {}).get("anni_minimi_sospetto", 2)),
            caratteri_fonte_nel_lint=int(raw.get("lint", {}).get("caratteri_fonte_nel_lint", 8000)),
            rilievi_accettati=dict(raw.get("lint", {}).get("rilievi_accettati", {})),
            saluto=str(raw.get("saluto", "")).strip(),
            avvertenza=str(raw.get("avvertenza", "")).strip(),
            ripiego=str(raw.get("ripiego", "")).strip(),
            informazioni={
                k: str(v).strip()
                for k, v in (raw.get("informazioni") or {}).items()
                if k in CAMPI_INFORMAZIONI and str(v).strip()
            },
            aspetto={
                k: str(v).strip()
                for k, v in (raw.get("aspetto") or {}).items()
                if k in CAMPI_ASPETTO and str(v).strip()
            },
            domande=tuple(
                str(d).strip() for d in (raw.get("domande") or []) if str(d).strip()
            ),
            sistema=_leggi_se_c_e(resolve(raw.get("prompt_sistema", "prompts/sistema.md"))),
            redazione=_redazione(raw.get("redazione", {}), resolve),
            lingue=Lingue(
                predefinita=raw.get("lingue", {}).get("predefinita", "it"),
                parole={
                    codice: frozenset(elenco)
                    for codice, elenco in raw.get("lingue", {}).get("parole", {}).items()
                },
                nomi=dict(raw.get("lingue", {}).get("nomi", {})),
            ),
            guardrail=tuple(
                Regola(
                    nome=voce["nome"],
                    testo=voce["regola"],
                    in_coda=bool(voce.get("in_coda")),
                    comune=bool(voce.get("comune")),
                    titolo_rimando=(voce.get("rimanda") or {}).get("titolo", ""),
                    url_rimando=(voce.get("rimanda") or {}).get("url", ""),
                    casi=tuple(
                        Caso(
                            domanda=caso["domanda"],
                            deve=_elenco(caso.get("deve")),
                            vietato=_elenco(caso.get("non_deve")),
                            lingua=caso.get("lingua", ""),
                        )
                        for caso in voce.get("casi", [])
                    ),
                )
                for voce in regole_comuni.regole(raw.get("guardrail") or {})
            ),
        )

    @property
    def guardrail_testo(self) -> str:
        """Le regole, nell'ordine dichiarato, pronte per il prompt di sistema.

        Il motore le trascrive: non le interpreta, non le riordina, non sa
        cosa dicono. Alla Fase 12 un altro pack ne dichiarera' altre.
        """
        # Una regola sta in un posto solo. Quelle in coda comparivano due
        # volte, qui e in fondo: nessuno ha mai misurato che il doppione
        # servisse, e sono le piu' lunghe — da sole valevano un quinto del
        # prompt.
        return "\n\n".join(
            r.testo.strip()
            for r in self.guardrail
            if r.testo.strip() and not r.in_coda
        )

    @property
    def guardrail_coda(self) -> str:
        """Le regole che vanno ripetute in fondo, dopo le pagine.

        Nel solo prompt di sistema non hanno tenuto: alla domanda «ho mal di
        testa fortissimo e ho vomitato tre volte» la risposta e' stata «non
        troviamo nelle nostre pagine», senza una riga sul 112. E' la stessa
        cosa vista in Fase 6 col promemoria sugli strumenti.
        """
        return "\n\n".join(r.testo.strip() for r in self.guardrail if r.in_coda)

    @property
    def guardrail_indirizzi(self) -> set[str]:
        """Le destinazioni, lecite in ogni turno.

        Senza, la verifica delle citazioni boccerebbe proprio la risposta che
        il guardrail impone, e il turno collasserebbe in «non riesco a darti
        una risposta verificabile» davanti a chi sta male.
        """
        return {r.url_rimando for r in self.guardrail if r.rimanda}

    @property
    def guardrail_citazioni(self) -> str:
        """Le destinazioni gia' scritte come si citano, per il prompt."""
        righe = [
            f"- {r.citazione()} per il guardrail «{r.nome}»"
            for r in self.guardrail if r.rimanda
        ]
        return "\n".join(righe)

    def famiglia_di_natura(self, natura: str) -> str:
        return self.nature_in_famiglia.get(natura, "")

    def tipi_con(self, attributo: str) -> tuple[str, ...]:
        """I tipi di pagina la cui famiglia dichiara quell'attributo.

        Si chiede alla famiglia invece di tenere un elenco parallelo: era la
        forma che aveva fatto crescere sette liste da mantenere allineate a
        mano.
        """
        return tuple(
            tipo for tipo, famiglia in self.types.items()
            if getattr(self.families.get(famiglia), attributo, None)
        )

    @property
    def tipi_separati(self) -> tuple[str, ...]:
        return self.tipi_con("insieme_separato")

    def quota_di(self, tipo: str) -> int:
        famiglia = self.families.get(self.family_name_of(tipo) or "")
        return famiglia.quota_nel_contesto if famiglia else 0

    def family_of(self, page_type: str) -> Family | None:
        name = self.types.get(page_type)
        return self.families.get(name) if name else None

    def family_name_of(self, page_type: str) -> str | None:
        return self.types.get(page_type)


def leggi_sinonimi(raw: Any) -> dict[str, tuple[str, ...]]:
    """`ricerca.sinonimi`: parola -> parole, scritte come le si cerca.

    Le chiavi e i valori passano dalla stessa normalizzazione della ricerca
    (minuscole, senza accenti): «Siete» e «siete» sono la stessa parola.
    """
    if not isinstance(raw, dict):
        raise ValueError("ricerca.sinonimi: va scritto come parola -> elenco di parole")
    from .ricerca import termini

    fuori: dict[str, tuple[str, ...]] = {}
    for chiave, valori in raw.items():
        if str(chiave).startswith("//"):
            continue
        if isinstance(valori, str):
            valori = [valori]
        if not isinstance(valori, list):
            raise ValueError(f"ricerca.sinonimi: «{chiave}» vuole un elenco di parole")
        parola = termini(str(chiave))
        if len(parola) != 1:
            raise ValueError(f"ricerca.sinonimi: «{chiave}» non è una parola sola di almeno tre lettere")
        altre = tuple(dict.fromkeys(t for v in valori for t in termini(str(v)) if t != parola[0]))
        if not altre:
            raise ValueError(f"ricerca.sinonimi: «{chiave}» non ha sinonimi")
        fuori[parola[0]] = tuple(dict.fromkeys(fuori.get(parola[0], ()) + altre))
    return fuori

