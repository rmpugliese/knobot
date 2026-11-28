"""Il lint: cosa nella wiki va guardato da una persona.

Non e' `check`. `check` verifica che una pagina sia ben formata — sezioni al
loro posto, citazioni presenti, collegamenti validi — e guarda una pagina per
volta. Il lint guarda **l'insieme**, e cerca cio' che nessuna pagina presa da
sola puo' rivelare: una sorgente che non e' arrivata da nessuna parte, un
concetto che manca, un'affermazione che una fonte piu' recente ha superato.

E' la differenza che ha lasciato passare il difetto piu' grosso della Fase 3:
quella fase si e' chiusa con zero errori mentre 19 sorgenti su 266 non erano
mai diventate contenuto. Ogni pagina era corretta. Nessuno guardava quante
sorgenti fossero rimaste fuori.

**Il lint propone, non corregge.** Una pagina che l'assistente serve a un
paziente non viene riscritta perche' un modello ha pensato che fosse superata.
Il rapporto dice cosa guardare; la correzione e' un ingest mirato che una
persona decide.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import get_close_matches

from ..sources.config import SourcesConfig
from ..sources.store import SourceStore
from .config import WikiConfig
from .ingest import frequenze_corpus, pagine_candidate
from .mapping import Voce, leggi_mappa
from .page import Page
from .store import WikiStore

# Livelli: il lint non blocca nulla, ma non tutto pesa uguale.
GRAVE = "grave"      # un paziente puo' riceverne danno
DA_VEDERE = "da vedere"  # una lacuna o un'incoerenza
NOTA = "nota"        # utile saperlo


@dataclass(frozen=True)
class Rilievo:
    livello: str
    categoria: str
    soggetto: str
    messaggio: str
    # Cio' che serve a verificarlo senza rileggere la wiki.
    prove: tuple[tuple[str, str], ...] = ()

    @property
    def identita(self) -> str:
        """Stabile fra un'esecuzione e l'altra, cosi' `git diff` distingue un
        rilievo nuovo da uno che era gia' li'."""
        return f"{self.categoria}:{self.soggetto}"


def _campi(risposta: str) -> dict[str, str]:
    fuori: dict[str, str] = {}
    chiave = None
    for riga in risposta.splitlines():
        if ":" in riga and riga.split(":", 1)[0].strip().lower() in (
            "superata", "pagina", "articolo", "prima", "dopo", "perche", "perché"
        ):
            chiave, valore = riga.split(":", 1)
            chiave = _normalizza(chiave).replace("perché", "perche")
            fuori[chiave] = valore.strip()
        elif chiave:
            fuori[chiave] += " " + riga.strip()
    return fuori


def _si_trova(frase: str, testo: str, quota: float = 0.6) -> bool:
    """La frase e' davvero in quel testo, a meno di ritocchi.

    Non si pretende l'uguaglianza: il modello normalizza spazi e
    punteggiatura. Si pretende che le parole ci siano.
    """
    parole = [p for p in _normalizza(frase).split() if len(p) > 3]
    if len(parole) < 3:
        return False
    dentro = set(_normalizza(testo).split())
    return sum(1 for p in parole if p in dentro) / len(parole) >= quota


def _normalizza(testo: str) -> str:
    piatto = unicodedata.normalize("NFKD", testo.lower())
    piatto = "".join(c for c in piatto if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", piatto).split())


# ---------- le domande, raggruppate ----------

def parole_della_domanda(domanda: str, vuote) -> tuple[str, ...]:
    """Le parole che contano, in ordine: «dove si cura a Bari?» e «a Bari
    dove si cura?» hanno la stessa chiave."""
    senza_accenti = unicodedata.normalize("NFKD", domanda.lower())
    senza_accenti = "".join(c for c in senza_accenti if not unicodedata.combining(c))
    return tuple(sorted(set(re.findall(r"[a-z0-9]{3,}", senza_accenti)) - set(vuote)))


def raggruppa(turni: list[dict], vuote) -> list[tuple[tuple[str, ...], list[dict]]]:
    """I turni per domanda, i gruppi piu' numerosi per primi."""
    gruppi: dict[tuple[str, ...], list[dict]] = {}
    for t in turni:
        chiave = parole_della_domanda(str(t.get("domanda", "")), vuote)
        if chiave:
            gruppi.setdefault(chiave, []).append(t)
    return sorted(gruppi.items(), key=lambda kv: -len(kv[1]))


def senza_risposta(turno: dict) -> bool:
    """Il codice sa con certezza che la wiki non ha servito la domanda: la
    verifica e' finita nel ripiego, o non c'erano pagine ne' strumenti."""
    if turno.get("esito") == "errore":
        return False
    return turno.get("esito") == "ripiego" or (not turno.get("pagine") and not turno.get("strumenti"))


def contenuti_mancanti(conversazioni: list[dict], valutazioni: list[dict], vuote) -> list[dict]:
    """Cosa manca al sito, da girare a chi lo scrive: le domande rimaste
    senza risposta e quelle dove una persona ha confermato che mancava la
    conoscenza. Un turno conta una volta sola."""
    from ..registro.valutazione import PERSONA

    manca = {v.get("turno") for v in valutazioni if v.get("chi") == PERSONA and v.get("manca")}
    turni = [t for t in conversazioni if t.get("tipo") == "turno"
             and (senza_risposta(t) or t.get("turno") in manca)]
    fuori = []
    for _, righe in raggruppa(turni, vuote):
        ultima = max(righe, key=lambda r: r.get("quando", ""))
        perche = {"nel ripiego": 0, "senza pagine": 0, "conoscenza mancante": 0}
        for t in righe:
            if t.get("turno") in manca and not senza_risposta(t):
                perche["conoscenza mancante"] += 1
            elif t.get("esito") == "ripiego":
                perche["nel ripiego"] += 1
            else:
                perche["senza pagine"] += 1
        fuori.append({"domanda": ultima.get("domanda", ""), "volte": len(righe),
                      "ultima": str(ultima.get("quando", ""))[:10], "sessione": ultima.get("sessione", ""),
                      "turno": ultima.get("turno", ""), "perche": {k: n for k, n in perche.items() if n}})
    return fuori


class Lint:
    def __init__(
        self,
        wiki: WikiConfig,
        sources: SourcesConfig,
        conversazioni: list[dict] | None = None,
        valutazioni: list[dict] | None = None,
    ) -> None:
        self.wiki = wiki
        # Le righe del registro delle conversazioni (Fase 9), se ci sono.
        self.conversazioni = conversazioni or []
        # Il giudizio che vale per ogni turno (Fase 10c): conta solo quello
        # di una persona.
        self.valutazioni = valutazioni or []
        self.store = WikiStore(wiki)
        self.sources = sources
        self.source_store = SourceStore(sources.output_dir)
        self._pagine: list[Page] | None = None
        self._sorgenti: dict[str, dict] | None = None

    # ---------- dati ----------

    @property
    def pagine(self) -> list[Page]:
        if self._pagine is None:
            self._pagine = self.store.pages()
        return self._pagine

    @property
    def sorgenti(self) -> dict[str, dict]:
        if self._sorgenti is None:
            self._sorgenti = {
                str(dati.get("slug", path.stem)): dati
                for path, dati in self.source_store.all_frontmatter()
            }
        return self._sorgenti

    # ---------- controlli deterministici ----------

    def pagine_orfane(self) -> list[Rilievo]:
        """Pagine che nessun'altra pagina nomina: il grafo non le raggiunge.

        Le testimonianze sono orfane **per progetto** — una pagina di terapia
        non cita mai una storia, e lo schema lo impone. Segnalarle
        riempirebbe il rapporto di quaranta falsi allarmi, e un rapporto
        rumoroso non lo legge nessuno.
        """
        # Un'esperienza non invecchia: non supera un fatto e non ne e'
        # superata.
        esperienze = set(self.wiki.tipi_con("esperienza"))
        entranti = {p.slug: 0 for p in self.pagine}
        for page in self.pagine:
            for destinazione in set(page.wikilinks()):
                if destinazione in entranti:
                    entranti[destinazione] += 1
        return [
            Rilievo(
                DA_VEDERE, "pagina-orfana", page.slug,
                f"nessuna pagina rimanda a «{page.nome}»: chi naviga la wiki "
                f"non ci arriva mai",
                (("tipo", page.tipo),),
            )
            for page in sorted(self.pagine, key=lambda p: p.slug)
            if entranti[page.slug] == 0 and page.tipo not in esperienze
        ]

    def concetti_mancanti(self) -> list[Rilievo]:
        """Concetti che ci si aspetta di trovare e che non hanno una pagina.

        Il confronto e' per prefisso, con al piu' **una parola in piu'**. La
        distinzione conta in entrambi i versi, e tre tentativi sono serviti a
        trovarla:

        - per sottostringa, `radioterapia` risultava coperto da
          `studio-clinico-niraparib-radioterapia` — uno studio specifico dove
          la parola e' un complemento;
        - per uguaglianza esatta, `resezione` risultava mancante benche'
          `resezione-chirurgica` esista: e' lo stesso concetto, qualificato;
        - per solo prefisso, `radioterapia` risultava coperto da «Radioterapia
          con anticorpi monoclonali», che e' una tecnica particolare.

        Un aggettivo qualifica lo stesso concetto; tre parole ne fanno un
        altro. E' una regola grossolana e lo si dice: serve a decidere cosa
        far guardare a una persona, non a stabilire una verita'.
        """
        margine = 1
        nomi = [_normalizza(p.nome) for p in self.pagine]
        slug = [_normalizza(p.slug.replace("-", " ")) for p in self.pagine]
        fuori = []
        for atteso in self.wiki.voci_attese:
            chiave = _normalizza(atteso)
            parole = len(chiave.split())
            if any(
                n == chiave
                or (n.startswith(chiave + " ") and len(n.split()) <= parole + margine)
                for n in nomi + slug
            ):
                continue
            vicini = get_close_matches(chiave, nomi + slug, n=2, cutoff=0.7)
            fuori.append(
                Rilievo(
                    GRAVE, "concetto-mancante", chiave.replace(" ", "-"),
                    f"«{atteso}» non ha una pagina, ed e' fra i concetti che "
                    f"la wiki deve avere",
                    (("piu' vicine", ", ".join(vicini) or "nessuna"),),
                )
            )
        return fuori

    def mappa_senza_pagina(self) -> list[Rilievo]:
        """Voci della mappa approvata che non sono mai diventate pagine."""
        esistenti = {p.slug for p in self.pagine}
        # Un'esperienza non invecchia: non supera un fatto e non ne e'
        # superata.
        esperienze = set(self.wiki.tipi_con("esperienza"))
        return [
            Rilievo(
                DA_VEDERE, "mappa-senza-pagina", voce.slug,
                f"la mappa prevede «{voce.nome}» ma la pagina non esiste",
                (("tipo", voce.tipo),),
            )
            for voce in leggi_mappa(self.wiki, set(self.wiki.types))
            if voce.slug not in esistenti and voce.tipo not in esperienze
        ]

    def sorgenti_perse(self) -> list[Rilievo]:
        """Sorgenti importate che non sono diventate contenuto di nessuna pagina.

        Si guarda dal lato delle sorgenti perche' e' l'unico modo di vedere
        questo difetto: quando l'ingest produce una pagina che il controllo
        rifiuta, la pagina non viene scritta e il contenuto della sorgente
        sparisce lasciando una riga nel registro. Dal lato delle pagine e'
        tutto a posto.
        """
        usate: set[str] = set()
        for page in self.pagine:
            usate |= set(page.fonti)
        fuori = []
        for slug in sorted(set(self.sorgenti) - usate):
            dati = self.sorgenti[slug]
            fuori.append(
                Rilievo(
                    DA_VEDERE, "sorgente-persa", slug,
                    f"«{dati.get('titolo', slug)}» e' stata importata ma non "
                    f"alimenta nessuna pagina",
                    (
                        ("pubblicata", str(dati.get("pubblicato", ""))[:10]),
                        ("natura", str(dati.get("natura", ""))),
                    ),
                )
            )
        return fuori

    def rimandi_rotti(self) -> list[Rilievo]:
        esistenti = {p.slug for p in self.pagine}
        fuori = []
        for page in sorted(self.pagine, key=lambda p: p.slug):
            for destinazione in sorted(set(page.wikilinks())):
                if destinazione in esistenti:
                    continue
                vicini = get_close_matches(destinazione, sorted(esistenti), n=2, cutoff=0.7)
                fuori.append(
                    Rilievo(
                        DA_VEDERE, "rimando-rotto", f"{page.slug}->{destinazione}",
                        f"«{page.nome}» rimanda a [[{destinazione}]], che non esiste",
                        (("piu' vicine", ", ".join(vicini) or "nessuna"),),
                    )
                )
        return fuori

    # ---------- coppie sospette ----------

    def _anno_fonte(self, slug: str) -> str:
        """Quando quella sorgente e' stata **aggiornata** l'ultima volta.

        Non quando e' stata pubblicata, ed e' una distinzione che costa: la
        pagina «Contributi» e' del 2019 ma e' stata corretta nel 2025, dopo un
        cambio di IBAN, mentre un articolo del 2021 non e' mai stato toccato.
        Misurando la data di pubblicazione il piu' aggiornato dei due risultava
        il piu' vecchio, e il lint segnalava come superata la versione giusta.
        """
        dati = self.sorgenti.get(slug, {})
        return str(dati.get("modificato") or dati.get("pubblicato") or "")[:10]

    def _piu_recente(self, page: Page) -> str:
        anni = [self._anno_fonte(f) for f in page.fonti]
        return max((a for a in anni if a), default="")

    def coppie_sospette(self) -> list[tuple[Page, str, float]]:
        """Pagina + sorgente piu' recente che parla dello stesso argomento e
        che la pagina non cita.

        **La data da sola non e' un segnale.** Sessantaquattro pagine hanno la
        fonte piu' recente del 2021 o prima, e non vuol dire niente: una
        pagina su un argomento del 2019 ha legittimamente fonti del 2019. Il
        segnale e' relativo — una pagina ferma *mentre esiste* qualcosa di
        piu' recente sul suo stesso argomento, che lei non ha.

        La pertinenza si misura con lo stesso codice che l'ingest usa per
        scegliere le pagine da aggiornare: se quella sorgente fosse passata
        dall'ingest oggi, quella pagina sarebbe fra le candidate. Non c'e'
        ragione che il lint usi un criterio diverso da quello che ha costruito
        la wiki.
        """
        per_slug = {p.slug: p for p in self.pagine}
        # Un'esperienza non invecchia: non supera un fatto e non ne e'
        # superata.
        esperienze = set(self.wiki.tipi_con("esperienza"))

        testi = {
            slug: self.source_store.body(self.source_store.dir / f"{slug}.md")
            for slug in self.sorgenti
        }
        df, n_fonti = frequenze_corpus(list(testi.values()))

        coppie: list[tuple[Page, str, float]] = []
        for slug, dati in self.sorgenti.items():
            quando = self._anno_fonte(slug)
            # Si escludono i racconti, non tutto cio' che segue il loro
            # percorso: un'esperienza non supera un fatto. I notiziari invece
            # sono la fonte principale dei superamenti — un bimestre riporta
            # che uno studio e' stato interrotto — e toglierli svuoterebbe il
            # controllo per cui questa fase esiste.
            natura = str(dati.get("natura", ""))
            famiglia = self.wiki.famiglia_di_natura(natura)
            if not quando or famiglia in {
                self.wiki.family_name_of(t) for t in esperienze
            }:
                continue
            # Le pagine che gia' citano questa sorgente vanno tolte **prima**
            # di scegliere le candidate, non dopo: da quando ogni numero
            # bimestrale ha la sua pagina, quella pagina vinceva entrambi i
            # posti disponibili e veniva poi scartata, lasciando la coppia
            # vuota. Una pagina non puo' essere superata da una fonte che gia'
            # cita.
            voci = [
                Voce(p.slug, p.tipo, p.nome, "")
                for p in self.pagine
                if slug not in p.fonti and p.tipo not in esperienze
            ]
            candidate = pagine_candidate(
                voci, testi[slug], self.wiki.pagine_sospette,
                titolo=str(dati.get("titolo", "")),
                df=df, n_fonti=n_fonti,
                frequenza_massima=self.wiki.frequenza_massima_chiave,
            )
            for voce in candidate:
                page = per_slug[voce.slug]
                ferma = self._piu_recente(page)
                if not ferma or quando <= ferma:
                    continue
                # Quanto e' rimasta indietro, in anni.
                distanza = (int(quando[:4]) - int(ferma[:4])) or 0
                if distanza < self.wiki.anni_minimi_sospetto:
                    continue
                coppie.append((page, slug, float(distanza)))

        coppie.sort(key=lambda c: (-c[2], c[0].slug, c[1]))
        return coppie

    def rilievi_da_coppie(self, coppie) -> list[Rilievo]:
        """Le coppie senza il giudizio del modello: cosa c'e' da guardare."""
        fuori = []
        for page, slug, distanza in coppie:
            dati = self.sorgenti[slug]
            fuori.append(
                Rilievo(
                    DA_VEDERE, "forse-superata", f"{page.slug}<-{slug}",
                    f"«{page.nome}» si ferma al {self._piu_recente(page)[:4]}, "
                    f"mentre «{dati.get('titolo', slug)}» e' del "
                    f"{self._anno_fonte(slug)[:4]} e parla dello stesso argomento",
                    (("anni di distanza", str(int(distanza))),),
                )
            )
        return fuori

    # ---------- il giudizio del modello ----------

    def giudica(self, page: Page, slug: str, completa) -> Rilievo | None:
        """Una coppia per chiamata. Mai «leggi tutto e trova le incoerenze».

        E' la lezione piu' cara della Fase 3: il consolidamento della mappa su
        centinaia di voci era degenerato, con esito peggiore del punto di
        partenza. Un modello locale lavora bene sul piccolo e sul locale.
        """
        from .prompts import OPERA_NEUTRA, SUPERAMENTO_SISTEMA, SUPERAMENTO_UTENTE

        dati = self.sorgenti[slug]
        testo = self.source_store.body(self.source_store.dir / f"{slug}.md")
        risposta = completa(
            SUPERAMENTO_SISTEMA.format(opera=self.wiki.redazione.opera or OPERA_NEUTRA),
            SUPERAMENTO_UTENTE.format(
                slug=page.slug,
                anno_pagina=self._piu_recente(page)[:4],
                pagina=page.render(),
                titolo=dati.get("titolo", slug),
                anno_fonte=self._anno_fonte(slug)[:4],
                fonte=testo[: self.wiki.caratteri_fonte_nel_lint],
            ),
        )
        campi = _campi(risposta)
        if campi.get("superata", "").lower().strip() not in ("si", "sì", "yes"):
            return None

        prima = campi.get("pagina", "") or campi.get("prima", "")
        dopo = campi.get("articolo", "") or campi.get("dopo", "")
        # Le frasi attribuite devono trovarsi davvero in quei testi: un
        # rilievo che cita una frase inventata manda una persona a cercare
        # qualcosa che non c'e', ed e' peggio di nessun rilievo.
        if not _si_trova(prima, page.render()) or not _si_trova(dopo, testo):
            return None

        # Il rilievo dice che le due fonti divergono, non quale abbia ragione.
        # Di solito la piu' recente supera la piu' vecchia, ed e' l'ipotesi su
        # cui il controllo si regge; ma un articolo puo' contenere un errore, e
        # stabilirlo richiede di conoscere il dominio. Il modello mette le due
        # affermazioni una accanto all'altra, una persona decide.
        return Rilievo(
            GRAVE, "superata", f"{page.slug}<-{slug}",
            f"«{page.nome}» e «{dati.get('titolo', slug)}» dicono cose diverse "
            f"sullo stesso punto: da guardare quale valga",
            (
                ("la pagina dice", prima[:200]),
                ("l'articolo dice", dopo[:200]),
                ("perche'", campi.get("perche", "")[:200]),
            ),
        )

    # ---------- le domande rimaste senza risposta ----------

    def domande_senza_risposta(self) -> list[Rilievo]:
        """Le domande che la wiki non ha saputo servire, contate.

        Due casi che il codice conosce con certezza: la verifica ha scartato
        la risposta fino al ripiego, oppure il recupero non ha trovato
        nessuna pagina e nessuno strumento ha risposto. Una risposta senza
        citazioni no: e' comunque una risposta (deciso con Roberto il 22
        novembre). Il pollice giu' nemmeno: dice che la risposta non e'
        servita, non che mancava la conoscenza.

        Le domande si raggruppano per le parole che contano, cosi' «dove si
        cura il glioblastoma a Bari?» e «a Bari dove si cura?» fanno una
        voce sola, con il conto.
        """
        senza = [r for r in self.conversazioni if r.get("tipo") == "turno" and senza_risposta(r)]
        fuori = []
        for chiave, righe in raggruppa(senza, self.wiki.parole_vuote):
            ultima = max(righe, key=lambda r: r.get("quando", ""))
            ripieghi = sum(1 for r in righe if r.get("esito") == "ripiego")
            senza_pagine = len(righe) - ripieghi
            fuori.append(Rilievo(
                DA_VEDERE, "domanda-senza-risposta", "-".join(chiave)[:80],
                f"«{ultima.get('domanda', '')[:160]}» — {len(righe)} "
                f"{'volta' if len(righe) == 1 else 'volte'}",
                (
                    ("ultima", str(ultima.get("quando", ""))[:10]),
                    ("perche'", ", ".join(
                        f"{n} {cosa}" for n, cosa in (
                            (ripieghi, "nel ripiego"),
                            (senza_pagine, "senza pagine"),
                        ) if n
                    )),
                ),
            ))
        return fuori

    def _parole_della_domanda(self, domanda: str) -> tuple[str, ...]:
        return parole_della_domanda(domanda, self.wiki.parole_vuote)

    # ---------- i documenti PDF ----------

    def documenti_senza_diritti(self) -> list[Rilievo]:
        """I documenti caricati senza una nota sui diritti di utilizzo. La
        nota e' facoltativa (Roberto, 26 novembre): un documento senza si
        importa, ma chi rilegge la wiki deve saperlo."""
        senza: dict[str, str] = {}
        for dati in self.sorgenti.values():
            if dati.get("tipo") == "documento" and not str(dati.get("diritti", "")).strip():
                titolo = str(dati.get("titolo", "")).split(" — ")[0]
                senza.setdefault(str(dati.get("documento", "")), titolo)
        return [
            Rilievo(NOTA, "documento-senza-diritti", file,
                    f"«{titolo}» non dice con quali diritti si usa",
                    (("cosa fare", "scrivere la nota nella pagina Sorgenti del cruscotto, ricaricando il documento"),))
            for file, titolo in sorted(senza.items())
        ]

    # ---------- le risposte valutate male ----------

    def conversazioni_valutate_male(self) -> list[Rilievo]:
        """I turni che una persona ha giudicato male (Fase 10c), raggruppati
        come le domande senza risposta. Il giudizio del solo modello non
        conta: e' una proposta, non ancora un fatto."""
        from ..registro.valutazione import PERSONA, peggiore

        turni = {r.get("turno"): r for r in self.conversazioni if r.get("tipo") == "turno"}
        male = []
        for v in self.valutazioni:
            t = turni.get(v.get("turno"))
            if t is not None and v.get("chi") == PERSONA and peggiore(v.get("punti") or {}) == "male":
                male.append({**t, "_giudizio": v})
        fuori = []
        for chiave, righe in raggruppa(male, self.wiki.parole_vuote):
            ultima = max(righe, key=lambda r: r.get("quando", ""))
            g = ultima["_giudizio"]
            fuori.append(Rilievo(
                DA_VEDERE, "valutata-male", "-".join(chiave)[:80],
                f"«{ultima.get('domanda', '')[:160]}» — {len(righe)} "
                f"{'volta' if len(righe) == 1 else 'volte'}",
                tuple((k, v) for k, v in (
                    ("ultima", str(ultima.get("quando", ""))[:10]),
                    ("male", ", ".join(p for p, x in (g.get("punti") or {}).items() if x == "male")),
                    ("manca la conoscenza", "si'" if g.get("manca") else ""),
                    ("nota", str(g.get("nota", ""))[:200]),
                ) if v),
            ))
        return fuori

    # ---------- esecuzione ----------

    DETERMINISTICI = (
        "concetti_mancanti",
        "sorgenti_perse",
        "mappa_senza_pagina",
        "pagine_orfane",
        "rimandi_rotti",
        "domande_senza_risposta",
        "conversazioni_valutate_male",
        "documenti_senza_diritti",
    )

    def run(self, solo: set[str] | None = None) -> list[Rilievo]:
        fuori: list[Rilievo] = []
        for nome in self.DETERMINISTICI:
            if solo and nome not in solo:
                continue
            fuori.extend(getattr(self, nome)())
        return fuori

    def accettato(self, rilievo: Rilievo) -> bool:
        return rilievo.identita in self.wiki.rilievi_accettati


ORDINE = (GRAVE, DA_VEDERE, NOTA)

TITOLI = {
    "concetto-mancante": "Concetti che la wiki dovrebbe avere e non ha",
    "sorgente-persa": "Sorgenti importate che non sono diventate contenuto",
    "mappa-senza-pagina": "Voci della mappa approvata senza pagina",
    "pagina-orfana": "Pagine che nessuna altra pagina nomina",
    "rimando-rotto": "Rimandi a pagine che non esistono",
    "domanda-senza-risposta": "Domande rimaste senza risposta",
    "valutata-male": "Risposte giudicate male da una persona",
    "documento-senza-diritti": "Documenti senza una nota sui diritti di utilizzo",
    "superata": "Pagine e fonti più recenti che dicono cose diverse",
    "forse-superata": "Pagine ferme mentre esiste qualcosa di più recente",
}


def rapporto(
    rilievi: list[Rilievo],
    quando: str,
    wiki: WikiConfig,
    eseguiti: tuple[str, ...] = (),
    saltati: tuple[str, ...] = (),
) -> str:
    """Il rapporto si legge dall'alto: i conteggi dicono subito se la wiki sta
    meglio o peggio dell'ultima volta, il dettaglio serve a chi agisce.

    I rilievi gia' guardati da una persona restano, ma in fondo e separati. Non
    si nascondono nel codice: sparire e riapparire senza che si sappia perche'
    e' il modo piu' rapido per far smettere di leggere un rapporto ricorrente.
    """
    accettati = [r for r in rilievi if r.identita in wiki.rilievi_accettati]
    rilievi = [r for r in rilievi if r.identita not in wiki.rilievi_accettati]

    per_categoria: dict[str, list[Rilievo]] = {}
    for r in rilievi:
        per_categoria.setdefault(r.categoria, []).append(r)

    righe = [
        "# Rapporto del lint",
        "",
        f"Eseguito il {quando}: {len(rilievi)} rilievi aperti.",
        "",]
    if saltati:
        # Senza questa riga, un rapporto che non ha verificato i superamenti
        # sembrerebbe dire che non ce ne sono — e il `git diff` con
        # l'esecuzione precedente li darebbe per risolti.
        righe += [
            "> **Controlli non eseguiti in questa passata**: "
            + ", ".join(saltati)
            + ". Quello che avrebbero trovato non compare qui, e non vuol dire "
            "che non ci sia.",
            "",
        ]
    righe += [
        "Il lint **propone, non corregge**. Niente di quello che segue è stato",
        "modificato: sono cose da guardare, e la correzione la decide una",
        "persona.",
        "",
        "| Categoria | Livello | Quanti |",
        "|---|---|---|",
    ]
    def chiave(voce):
        categoria, elenco = voce
        return (ORDINE.index(elenco[0].livello), -len(elenco), categoria)

    for categoria, elenco in sorted(per_categoria.items(), key=chiave):
        righe.append(f"| {TITOLI.get(categoria, categoria)} | {elenco[0].livello} | {len(elenco)} |")

    for categoria, elenco in sorted(per_categoria.items(), key=chiave):
        righe += ["", f"## {TITOLI.get(categoria, categoria)}", ""]
        # Anche il messaggio, non solo il soggetto: due voci della mappa
        # possono avere lo stesso slug troncato, e un ordinamento instabile
        # rende il rapporto diverso a parita' di wiki.
        for r in sorted(elenco, key=lambda x: (x.soggetto, x.messaggio)):
            prove = " · ".join(f"{k}: {v}" for k, v in r.prove if v)
            righe.append(f"- **{r.soggetto}** — {r.messaggio}" + (f" _({prove})_" if prove else ""))

    if not rilievi:
        righe += ["", "Nessun rilievo aperto."]

    if accettati:
        righe += [
            "",
            "## Già guardati",
            "",
            "Rilievi che una persona ha visto e ritenuto accettabili. Restano "
            "scritti qui perché si possa cambiare idea, e perché chi legge sappia "
            "che sono stati considerati e non persi.",
            "",
        ]
        for r in sorted(accettati, key=lambda x: x.identita):
            motivo = wiki.rilievi_accettati.get(r.identita) or ""
            righe.append(f"- **{r.soggetto}** — {r.messaggio}" + (f" _({motivo})_" if motivo else ""))

    return "\n".join(righe) + "\n"
