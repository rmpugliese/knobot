"""Un turno: si recupera, si risponde, si verifica.

Il primo disegno di questa fase dava al modello degli strumenti e gli lasciava
decidere cosa cercare e cosa aprire. Misurandolo, tutti i difetti stavano in
quelle decisioni — leggeva una pagina sola mentre cinque erano recuperabili,
sceglieva l'insieme sbagliato, rispondeva da un elenco senza aprirlo.
Recuperare le pagine pertinenti non e' una decisione: e' un'operazione
meccanica, e la fa il codice.

Restano due garanzie.

**Ogni esecuzione termina con `done` oppure `error`**, mai con nessuno dei due:
senza questa regola l'interfaccia non sa quando smettere di attendere.

**Il testo non si mostra finche' non e' verificato.** Chi legge non deve vedere
comparire una risposta e poi sparire, ne' un indirizzo che il modello si e'
inventato: e' peggio di nessun indirizzo, perche' sembra una prova.

Alla Fase 6 gli strumenti sono tornati, perche' interrogare il registro delle
sperimentazioni e' una decisione vera: costa una chiamata di rete e dipende da
cosa la persona ha scritto. **O lo strumento o la wiki**: prima una chiamata
breve chiede al modello quale strumento serve, se ne serve uno; se lo
sceglie, la risposta viene solo da lui, altrimenti dalle pagine. La scelta e'
del modello, perche' capire di cosa parla una domanda non e' deterministico;
leggere il nome che ha scritto, chiamare lo strumento e cercare le pagine lo
fa il codice. Non chiamare nulla resta una risposta possibile, ed e' quella
che la misura guarda.
"""
from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from ..api import events
from ..llm.client import LLMClient, LLMError
from ..azioni import modulo as modulo_azione
from ..mcpclient.registry import Registro
from ..wiki.config import WikiConfig
from .citazioni import ripara, verifica
from .prompts import (
    CONTESTO,
    DOPO_IL_MODULO,
    PROPOSTA_DEL_MODULO,
    GUARDRAIL_IN_CODA,
    LO_STRUMENTO,
    NON_VERIFICABILE,
    RIMEDIO,
    RISPONDI_NELLA_LINGUA,
    SOLO_STRUMENTO,
    TRADUCI,
    esito_in_contesto,
    precompila,
    scegli_strumento,
    strumento_muto,
    strumento_scelto,
    system_message,
)
from .recupero import Contesto, Recupero, gia_verificati, query

log = logging.getLogger("knobot")


@dataclass
class Traccia:
    """Cosa e' successo in un turno. Serve alla misura, non all'utente."""

    pagine_recuperate: list[str] = field(default_factory=list)
    rimedi: int = 0
    # Con cosa si e' cercato, quando la domanda non era nella lingua della
    # wiki: senza, un recupero sbagliato non si distingue da una traduzione
    # sbagliata.
    tradotta: str = ""
    riparazioni: int = 0
    motivi: list[str] = field(default_factory=list)
    # Cosa e' stato chiamato, con cosa e per quanto: e' la materia della
    # misura sulla selezione degli strumenti.
    strumenti: list[str] = field(default_factory=list)
    chiamate: list[dict[str, Any]] = field(default_factory=list)
    # Cosa ha scritto il modello quando gli si e' chiesto quale strumento
    # serve: la riga cosi' com'e', prima che il codice la legga. Senza, una
    # scelta sbagliata non si distingue da una lettura sbagliata.
    scelta: str = ""
    # Cio' che gli strumenti hanno restituito, ridotto. Serve a dire se un
    # codice comparso nella risposta era stato davvero consegnato: il modello
    # ha prodotto una tabella di undici studi «che nominano MGMT» quando
    # erano tre, e gli indirizzi erano tutti autentici.
    risultati: list[str] = field(default_factory=list)
    # I secondi di ogni passo del turno, per nome: la lingua, la scelta, la
    # wiki o lo strumento, la scrittura, il controllo delle fonti. Servono a
    # sapere dove va il tempo prima di decidere come ridurlo.
    tempi: dict[str, float] = field(default_factory=dict)
    # Della prima stesura: quanto testo entra nel modello, quanto ne esce, e
    # quanto si aspetta il primo pezzo. Il primo dice quanto pesa il contesto,
    # gli altri due quanto scrive e a che velocita'.
    caratteri_in: int = 0
    caratteri_out: int = 0
    primo_token_s: float = 0.0
    # In che lingua era la domanda, e se la risposta e' stata il ripiego: il
    # registro lo scrive, e il lint della wiki cerca i ripieghi.
    lingua: str = ""
    ripiego: bool = False
    # Per la domanda di prova del cruscotto: i messaggi mandati al modello
    # per la prima stesura, e ogni stesura prima della verifica. Si
    # raccolgono solo se richiesti: in un turno vero sono il testo intero di
    # pagine e risposte, e il registro non deve tenerli.
    dettagli: bool = False
    # Un'azione della piattaforma proposta in questo turno (Fase 11): il suo
    # nome qualificato. Il turno finisce con un modulo, non con una risposta.
    azione: str = ""
    prompt: list[dict[str, Any]] = field(default_factory=list)
    stesure: list[str] = field(default_factory=list)
    # Le volte che il servizio del modello era occupato e si e' riprovato:
    # il motivo (lo stato, o «irraggiungibile») e i secondi aspettati.
    attese: list[dict[str, Any]] = field(default_factory=list)

    @property
    def pagine_lette(self) -> set[str]:
        return set(self.pagine_recuperate)


@dataclass
class Turno:
    """Tutto quello che serve al modello per rispondere, gia' pronto.

    Lo prepara `_prepara`, lo consuma `_rispondi`. Esiste perche' un
    generatore asincrono non puo' restituire un valore: prima questi pezzi
    erano variabili locali di una funzione di duecento righe, e l'ordine in
    cui nascevano contava — il registro consegnava indirizzi citabili prima
    che l'insieme dei citabili esistesse, e serviva una variabile d'appoggio
    per tenerli da parte. Qui l'insieme c'e' dall'inizio e ognuno ci
    aggiunge i suoi.
    """

    domanda: str = ""
    conversation: list[dict[str, Any]] = field(default_factory=list)
    contesto: Contesto | None = None
    # Gli indirizzi che la risposta puo' citare: le pagine recuperate, le
    # risposte gia' verificate dei turni prima, il registro, le destinazioni
    # dei guardrail.
    leciti: set[str] = field(default_factory=set)
    # Gli strumenti che questa installazione vede: quelli fra cui il modello
    # sceglie.
    schemi: list[dict[str, Any]] = field(default_factory=list)
    # Il risultato dello strumento scelto, gia' incorniciato per il contesto.
    # Vuoto se non ne e' stato scelto nessuno.
    registro: str = ""
    # Cio' che si puo' citare qualunque cosa succeda: le risposte gia'
    # verificate e le destinazioni dei guardrail.
    base: set[str] = field(default_factory=set)
    # Quando si chiama uno strumento, la risposta e' sua e basta: le pagine
    # escono dal contesto e si cita solo cio' che lo strumento ha
    # consegnato. Anche quando non risponde: allora lo si dice, senza
    # ripiegare sulla wiki — wiki e registro non si mescolano.
    solo_strumento: bool = False
    da_strumento: set[str] = field(default_factory=set)
    # Come si chiama, parlando al modello, lo strumento che ha risposto.
    chi: str = LO_STRUMENTO
    # In che lingua va la risposta.
    lingua_straniera: str = ""
    # Il modulo di un'azione, gia' pronto: se c'e', il turno finisce li'.
    modulo: dict[str, Any] | None = None

    @property
    def deve_citare(self) -> bool:
        if self.solo_strumento:
            return bool(self.da_strumento)
        return bool(self.contesto and not self.contesto.vuoto)


class Agent:
    def __init__(
        self,
        llm: LLMClient,
        recupero: Recupero | None = None,
        max_iterations: int = 3,
        mcp: Registro | None = None,
        wiki: WikiConfig | None = None,
    ) -> None:
        self.llm = llm
        self.recupero = recupero
        self.mcp = mcp
        # I guardrail del pack: il motore li compone nel prompt di sistema e
        # ne tiene lecite le destinazioni. Non sa cosa dicono.
        self.wiki = wiki or (recupero.wiki if recupero is not None else None)
        # Un giro per la risposta, uno per l'eventuale rimedio sulle citazioni.
        self.max_iterations = max_iterations

    async def run(
        self,
        messages: list[dict[str, Any]],
        traccia: Traccia | None = None,
        strumenti_ammessi: list[str] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Un turno, in due tempi: si prepara, e poi il modello risponde.

        Nel primo tempo il modello fa una cosa sola, scegliere lo strumento;
        il resto — la lingua, la ricerca nella wiki, la chiamata allo
        strumento — e' del codice, e si puo' guardare senza chiamarlo.
        """
        traccia = traccia if traccia is not None else Traccia()
        turno = Turno()
        async for evento in _cronometra(
            self._prepara(messages, traccia, strumenti_ammessi, turno), traccia
        ):
            yield evento
        if turno.modulo is not None:
            # Un'azione: il modello non risponde, propone. Parte solo cio'
            # che la persona confermera'.
            yield turno.modulo
            yield {"type": "token", "text": PROPOSTA_DEL_MODULO}
            yield {"type": "done"}
            return
        async for evento in _cronometra(self._rispondi(turno, traccia), traccia):
            yield evento
        if traccia.tempi:
            log.info(
                "tempi del turno: %s",
                " · ".join(f"{k} {v:.1f}s" for k, v in traccia.tempi.items()),
            )

    # ---------- prima del modello ----------

    async def _prepara(
        self,
        messages: list[dict[str, Any]],
        traccia: Traccia,
        strumenti_ammessi: list[str] | None,
        turno: Turno,
    ) -> AsyncIterator[dict[str, Any]]:
        turno.domanda = domanda = next(
            (m["content"] for m in reversed(messages) if m.get("role") == "user"), ""
        )
        turno.conversation = [
            system_message(
                self.wiki.sistema if self.wiki else "",
                self.wiki.guardrail_testo if self.wiki else "",
                self.wiki.guardrail_citazioni if self.wiki else "",
            )
        ]
        turno.leciti |= gia_verificati(messages)
        # Senza le destinazioni dei guardrail, la verifica boccerebbe proprio
        # la risposta che un guardrail impone — e il turno collasserebbe in
        # «non riesco a darti una risposta verificabile» davanti a chi sta
        # male.
        if self.wiki:
            turno.leciti |= self.wiki.guardrail_indirizzi
        turno.base = set(turno.leciti)
        turno.schemi = self.mcp.schemi_per(strumenti_ammessi) if self.mcp else []

        if self.recupero is None:
            turno.conversation += messages
            return

        # In che lingua e' scritta: lo decide il codice, contando le parole
        # funzionali. Deterministico, perche' piu' avanti va scritto al
        # modello come un fatto.
        lingue = self.wiki.lingue if self.wiki else None
        lingua = lingue.riconosci(domanda) if lingue else ""
        traccia.lingua = lingua
        straniera = bool(lingue) and lingua != lingue.predefinita

        cercata = query(messages)
        if straniera:
            # La ricerca e' nella lingua della wiki. Senza questo passo,
            # «how is glioblastoma diagnosed?» recuperava zero pagine in
            # comune con la stessa domanda in italiano.
            yield {"type": "tool_start", "tool": "lingua", "label": "Traduco la domanda"}
            fuori: dict[str, str] = {}
            async for evento in self._traduci(cercata, traccia, fuori):
                yield evento
            tradotta = fuori["testo"]
            yield {"type": "tool_end", "tool": "lingua", "ok": tradotta != cercata}
            traccia.tradotta = cercata = tradotta

        # **Lo strumento lo sceglie il modello**, con una chiamata che fa solo
        # questo e prima delle pagine: con le pagine gia' davanti, alla Fase 6,
        # non chiamava niente. Se lo sceglie, la wiki non si cerca nemmeno.
        scelto = ""
        if turno.schemi:
            yield {"type": "tool_start", "tool": "scelta", "label": "Capisco dove cercare"}
            esito: dict[str, str] = {}
            async for evento in self._scegli(_per_la_scelta(messages), turno, traccia, esito):
                yield evento
            scelto = esito["scelto"]
            yield {"type": "tool_end", "tool": "scelta", "ok": True}

        # Fra un turno e l'altro resta solo cio' che e' stato detto: il
        # contesto si attacca alla domanda corrente e sparisce con lei,
        # cosi' la stessa domanda da' la stessa risposta a prescindere da
        # cosa e' stato chiesto prima.
        storia = [m for m in messages if m.get("role") in ("user", "assistant")][:-1]

        azione_di = getattr(self.mcp, "azione_di", None)
        azione = azione_di(scelto) if scelto and azione_di else None
        if azione is not None:
            async for evento in self._proponi(scelto, azione, messages, traccia, turno):
                yield evento
            return
        if scelto:
            turno.conversation += storia
            async for evento in self._interroga(scelto, traccia, turno, domanda):
                yield evento
        else:
            yield {"type": "tool_start", "tool": "wiki", "label": "Cerco nella documentazione"}
            turno.contesto = contesto = self.recupero.per(cercata)
            traccia.pagine_recuperate = list(contesto.pagine)
            turno.leciti |= contesto.leciti
            yield {"type": "tool_end", "tool": "wiki", "ok": not contesto.vuoto}
            turno.conversation += storia

        turno.lingua_straniera = lingue.nome(lingua) if straniera else ""
        turno.conversation.append({"role": "user", "content": self._contesto(turno)})

    def _contesto(self, turno: Turno) -> str:
        """Il messaggio con la domanda: le pagine, oppure il solo risultato
        dello strumento quando ha risposto."""
        if turno.solo_strumento:
            testa = SOLO_STRUMENTO.format(chi=turno.chi, domanda=turno.domanda)
        else:
            testa = CONTESTO.format(pagine=turno.contesto.testo, domanda=turno.domanda)
        return testa + turno.registro + self._coda(turno, turno.lingua_straniera)

    def _solo_strumento(self, turno: Turno, indirizzi: set[str]) -> None:
        """Si e' chiamato uno strumento: la risposta viene solo da lui.

        Le pagine non si cercano e i loro indirizzi non sono citabili: si
        cita solo cio' che lo strumento ha consegnato. Quando le pagine
        c'erano, detto soltanto nel prompt, il modello ne aggiungeva in fondo
        una che nessuno aveva chiesto.
        """
        turno.solo_strumento = True
        turno.da_strumento |= indirizzi
        turno.leciti.clear()
        turno.leciti |= turno.base | turno.da_strumento

    def _coda(self, turno: Turno, lingua_straniera: str) -> str:
        """Cio' che va in fondo al contesto, dopo le pagine.

        Questo modello pesa la fine: e' li' che i guardrail e la lingua hanno
        tenuto, dopo essere stati ignorati nel prompt di sistema.
        """
        coda = ""
        if self.wiki and self.wiki.guardrail_coda:
            coda += GUARDRAIL_IN_CODA.format(regole=self.wiki.guardrail_coda)
        if lingua_straniera:
            coda += RISPONDI_NELLA_LINGUA.format(
                lingua=lingua_straniera.upper(), lingua_wiki=self._lingua_wiki()
            )
        return coda

    # ---------- il modello ----------

    async def _rispondi(self, turno: Turno, traccia: Traccia) -> AsyncIterator[dict[str, Any]]:
        conversation = turno.conversation
        contesto = turno.contesto

        for _ in range(self.max_iterations):
            # Nessuno strumento offerto: la scelta e' gia' stata fatta, e il
            # suo risultato, se c'e', e' in contesto.
            testo: list[str] = []
            assistant: dict[str, Any] | None = None
            # La parte lunga del turno. Annunciata, perche' chi aspetta veda
            # che si sta scrivendo e non che si e' fermato tutto.
            passo = ("rimedio", "Correggo una citazione") if traccia.rimedi else (
                "risposta", "Scrivo la risposta"
            )
            yield {"type": "tool_start", "tool": passo[0], "label": passo[1]}
            prima = not traccia.rimedi
            if prima:
                traccia.caratteri_in = sum(len(str(m.get("content") or "")) for m in conversation)
                if traccia.dettagli:
                    traccia.prompt = [dict(m) for m in conversation]
            partenza = time.monotonic()
            try:
                async for event in self.llm.stream(conversation):
                    if event["type"] == "token":
                        if prima and not testo:
                            traccia.primo_token_s = round(time.monotonic() - partenza, 2)
                        # Accumulato, non mostrato: finche' non e' verificato
                        # non deve comparire sullo schermo di nessuno.
                        testo.append(event["text"])
                    elif event["type"] == "message":
                        assistant = event["message"]
                    elif event["type"] == "attesa":
                        yield _attesa(event, traccia)
            except LLMError as exc:
                yield {"type": "tool_end", "tool": passo[0], "ok": False}
                yield {"type": "error", "code": exc.code, "message": str(exc)}
                return
            yield {"type": "tool_end", "tool": passo[0], "ok": assistant is not None}
            if prima:
                traccia.caratteri_out = len("".join(testo))

            if assistant is None:
                yield {
                    "type": "error",
                    "code": "llm_protocol",
                    "message": "Il modello non ha prodotto alcuna risposta.",
                }
                return

            risposta = "".join(testo) or str(assistant.get("content") or "")

            if contesto is not None and contesto.pagine and not turno.solo_strumento:
                pagine = [
                    p
                    for p in (self.recupero.indice.pagina(s) for s in contesto.pagine)
                    if p is not None
                ]
                risposta, riparati = ripara(
                    risposta, pagine, self.recupero.sorgenti, self.recupero.site
                )
                traccia.riparazioni += len(riparati)

            if traccia.dettagli:
                traccia.stesure.append(risposta)
            yield {"type": "tool_start", "tool": "verifica", "label": "Controllo le fonti"}
            esito = verifica(risposta, turno.leciti, turno.deve_citare)
            # Il motivo prima della fine del passo, cosi' chi guarda il passo
            # lo trova gia' scritto.
            if not esito.valida:
                traccia.motivi.append(esito.motivo)
            yield {"type": "tool_end", "tool": "verifica", "ok": esito.valida}
            if esito.valida or self.recupero is None:
                for pezzo in _pezzi(risposta):
                    yield pezzo
                yield {"type": "done"}
                return

            if traccia.rimedi:
                # Gia' avvisato una volta. Meglio dire che non si puo'
                # rispondere in modo verificabile che servire un'affermazione
                # senza fonte a chi ha appena ricevuto una diagnosi. La riga
                # e' del pack: la risposta scartata poteva essere quella che
                # diceva a qualcuno di chiamare i soccorsi.
                traccia.ripiego = True
                ripiego = (self.wiki.ripiego if self.wiki else "") or NON_VERIFICABILE
                for pezzo in _pezzi(ripiego):
                    yield pezzo
                yield {"type": "done"}
                return

            traccia.rimedi += 1
            conversation.append(assistant)
            conversation.append(
                {"role": "user", "content": RIMEDIO.format(motivo=esito.motivo)}
            )

        yield {
            "type": "error",
            "code": "max_iterations",
            "message": "Non sono riuscito a comporre una risposta verificabile.",
        }

    def _lingua_wiki(self) -> str:
        """Il nome della lingua della wiki, come lo scrive il pack."""
        lingue = self.wiki.lingue if self.wiki else None
        return lingue.nome(lingue.predefinita) if lingue else "italiano"

    async def _traduci(
        self, testo: str, traccia: Traccia, fuori: dict[str, str]
    ) -> AsyncIterator[dict[str, Any]]:
        """La domanda nella lingua della wiki, per cercarci dentro, in
        `fuori["testo"]`. Emette le attese, se il servizio e' occupato.

        Se la traduzione non riesce si cerca col testo originale: una
        ricerca peggiore e' meglio di un turno che non risponde.
        """
        fuori["testo"] = testo
        pezzi: list[str] = []
        try:
            async for evento in self.llm.stream(
                [
                    {"role": "system", "content": TRADUCI.format(lingua=self._lingua_wiki())},
                    {"role": "user", "content": testo},
                ]
            ):
                if evento["type"] == "token":
                    pezzi.append(evento["text"])
                elif evento["type"] == "attesa":
                    yield _attesa(evento, traccia)
        except LLMError:
            return
        fuori["testo"] = "".join(pezzi).strip() or testo

    async def _scegli(
        self, cercata: str, turno: Turno, traccia: Traccia, esito: dict[str, str]
    ) -> AsyncIterator[dict[str, Any]]:
        """Quale strumento serve a questa domanda, o nessuno: lo dice il
        modello. Il nome va in `esito["scelto"]`, vuoto se nessuno.

        Vede la domanda e le schede degli strumenti, non le pagine. Se la
        chiamata fallisce si va sulla wiki: una risposta dalle pagine e'
        meglio di un turno che non risponde, e il modello che dovrebbe
        scrivere quella risposta, se e' giu', lo dira' il turno stesso.
        """
        nomi = [s["function"]["name"] for s in turno.schemi]
        voci = [
            (nome, str(s["function"].get("description") or ""), self.mcp.scheda_di(nome).quando)
            for nome, s in zip(nomi, turno.schemi)
        ]
        esito["scelto"] = ""
        pezzi: list[str] = []
        contenuto = ""
        try:
            # Il compito «scelta»: se ci ragiona lo dice il profilo. Misurato il
            # 22 novembre su balanced: spento il ragionamento anche qui, il
            # turno passava da 36 a 7 secondi ma «quali sperimentazioni posso
            # fare?» e «ci sono studi aperti in italia?» non chiamavano piu'
            # il registro. Acceso solo qui, 8-18 secondi e tutti i casi giusti.
            async for evento in self.llm.stream(
                [
                    {"role": "system", "content": scegli_strumento(voci)},
                    {"role": "user", "content": cercata},
                ],
                compito="scelta",
            ):
                if evento["type"] == "token":
                    pezzi.append(evento["text"])
                elif evento["type"] == "message":
                    contenuto = str(evento["message"].get("content") or "")
                elif evento["type"] == "attesa":
                    yield _attesa(evento, traccia)
        except LLMError as exc:
            log.warning("scelta dello strumento non riuscita: %s", exc.code)
            traccia.scelta = f"[{exc.code}]"
            return
        traccia.scelta = ("".join(pezzi) or contenuto).strip()
        esito["scelto"] = strumento_scelto(traccia.scelta, nomi)

    async def _proponi(
        self,
        nome: str,
        azione: Any,
        messages: list[dict[str, Any]],
        traccia: Traccia,
        turno: Turno,
    ) -> AsyncIterator[dict[str, Any]]:
        """Il modulo di un'azione, con cio' che il modello sa gia' proporre.

        Una chiamata breve: il modello legge la conversazione e scrive solo i
        campi che gli spettano (l'oggetto, il riassunto). Se non risponde, il
        modulo arriva vuoto: la persona lo scrive da se'.
        """
        traccia.strumenti.append(nome)
        traccia.azione = nome
        yield {"type": "tool_start", "tool": nome, "label": self.mcp.etichetta_di(nome)}
        suoi = [(c.nome, c.etichetta) for c in azione.campi if c.dal_modello]
        valori: dict[str, str] = {}
        if suoi:
            conversazione = "\n".join(
                f"{'Chi scrive' if m.get('role') == 'user' else 'Assistente'}: {m.get('content') or ''}"
                for m in messages if m.get("role") in ("user", "assistant")
            )[-6000:]
            testo = ""
            try:
                async for evento in self.llm.stream(
                    [{"role": "user", "content": precompila(suoi, conversazione)}],
                    compito="scelta",
                ):
                    if evento["type"] == "message":
                        testo = str(evento["message"].get("content") or "")
                    elif evento["type"] == "attesa":
                        yield _attesa(evento, traccia)
            except LLMError as exc:
                log.warning("proposta del modulo non riuscita: %s", exc.code)
            valori = modulo_azione.proposta(testo, azione.campi)
        turno.modulo = {
            "type": "modulo",
            "azione": nome,
            "campi": [c.per_il_widget() for c in azione.campi],
            "valori": valori,
            "informativa": azione.informativa,
            "testo": DOPO_IL_MODULO,
        }
        yield {"type": "tool_end", "tool": nome, "ok": True}

    async def _interroga(
        self,
        nome: str,
        traccia: Traccia,
        turno: Turno,
        domanda: str,
    ) -> AsyncIterator[dict[str, Any]]:
        """Chiama lo strumento scelto e mette il suo risultato al posto delle
        pagine.

        Con gli argomenti fissi della sua scheda: la selezione delle voci la
        fa la riduzione, sulla domanda. Se non risponde lo si dice, e la wiki
        non entra al suo posto: o lo strumento o la wiki. Una pagina scritta
        una volta, davanti a chi ha chiesto cosa e' aperto adesso, sembrerebbe
        la risposta e non lo e'.
        """
        traccia.strumenti.append(nome)
        yield {"type": "tool_start", "tool": nome, "label": self.mcp.etichetta_di(nome)}
        inizio = time.monotonic()
        ok = False
        turno.chi = chi = self.mcp.chi_risponde_di(nome)
        dopo = self.mcp.scheda_di(nome).dopo_il_risultato
        try:
            ridotto = await self.mcp.chiama(nome, {}, domanda)
            traccia.risultati.append(ridotto.testo)
            turno.registro = esito_in_contesto(ridotto.testo, dopo, chi)
            self._solo_strumento(turno, ridotto.indirizzi)
            ok = True
        except Exception as exc:  # noqa: BLE001 - il turno continua senza
            log.warning("strumento muto: %s: %s", nome, type(exc).__name__)
            turno.registro = esito_in_contesto(
                strumento_muto(type(exc).__name__, chi), dopo, chi
            )
            self._solo_strumento(turno, set())
        traccia.chiamate.append(
            {
                "strumento": nome,
                "argomenti": {},
                "ok": ok,
                "secondi": round(time.monotonic() - inizio, 1),
            }
        )
        yield {"type": "tool_end", "tool": nome, "ok": ok}


def _attesa(evento: dict[str, Any], traccia: Traccia) -> dict[str, Any]:
    """Il servizio del modello e' occupato e il client riprova: la traccia
    lo ricorda, e il widget lo dice a chi aspetta, solo con i secondi."""
    secondi = evento.get("secondi", 0)
    traccia.attese.append({"motivo": str(evento.get("motivo", "")), "secondi": secondi})
    return events.attesa(secondi)


async def _cronometra(
    eventi: AsyncIterator[dict[str, Any]], traccia: Traccia
) -> AsyncIterator[dict[str, Any]]:
    """Lascia passare gli eventi e misura i passi: da un `tool_start` al suo
    `tool_end`. In un punto solo, cosi' nessun passo deve cronometrarsi da
    se', e un passo nuovo e' misurato senza che lo si ricordi."""
    iniziati: dict[str, float] = {}
    async for evento in eventi:
        tipo = evento.get("type")
        if tipo == "tool_start":
            iniziati[evento["tool"]] = time.monotonic()
        elif tipo == "tool_end" and evento["tool"] in iniziati:
            nome = evento["tool"]
            secondi = time.monotonic() - iniziati.pop(nome)
            traccia.tempi[nome] = round(traccia.tempi.get(nome, 0.0) + secondi, 2)
        yield evento


def _per_la_scelta(messages: list[dict[str, Any]]) -> str:
    """La domanda come la legge chi sceglie lo strumento.

    Non la stringa della ricerca, che ripete le parole per pesarle: la
    domanda com'e' stata scritta, e quella prima se c'e', perche' «e vicino a
    Napoli?» da sola non dice di cosa si parla.
    """
    domande = [str(m.get("content") or "") for m in messages if m.get("role") == "user"]
    if len(domande) < 2:
        return domande[-1] if domande else ""
    return f"Prima aveva chiesto: {domande[-2]}\nOra chiede: {domande[-1]}"


def _pezzi(testo: str, misura: int = 90):
    """Manda il testo verificato a pezzi, per non farlo comparire di colpo."""
    for i in range(0, len(testo), misura):
        yield {"type": "token", "text": testo[i:i + misura]}
