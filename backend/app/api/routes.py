"""Endpoint HTTP."""
from __future__ import annotations

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..agent.loop import Agent, Traccia
from ..archivio import nome_pack
from ..azioni.invio import InvioFallito, componi, manda
from ..azioni.modulo import GettoneNonValido, Moduli, valida
from ..agent.recupero import Recupero
from ..wiki.indice import costruisci
from ..agent.prompts import COMPLETO, SENZA_GUARDRAIL
from ..config import SSE_CONTRACT_VERSION, ProfiloMancante, dove_girano, settings
from ..installations import Installation, InstallationRegistry
from . import events
from .security import resolve_installation

log = logging.getLogger("knobot")
router = APIRouter()


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=40)
    # Generato dal browser e vivo quanto la scheda aperta: ricuce i turni di una
    # conversazione, non riconosce la persona fra una visita e l'altra.
    session_id: str = Field(default="", max_length=64)


class Conferma(BaseModel):
    # Il gettone dell'evento `modulo`, la sessione del turno, e cio' che la
    # persona ha visto e confermato.
    token: str = Field(min_length=10, max_length=2000)
    session_id: str = Field(min_length=1, max_length=64)
    valori: dict[str, str | bool] = Field(default_factory=dict, max_length=40)


class Feedback(BaseModel):
    # L'id del turno, come l'ha mandato l'evento `meta`: 32 cifre esadecimali.
    turno: str = Field(pattern=r"^[0-9a-f]{32}$")
    valore: Literal["su", "giu"]


def _guardrail(request: Request):
    wiki = getattr(request.app.state, "wiki_config", None)
    return list(wiki.guardrail) if wiki else []


def _strumenti_salute(request: Request) -> dict:
    mcp = getattr(request.app.state, "mcp", None)
    if mcp is None:
        return {"registro": "assente"}
    registry: InstallationRegistry = request.app.state.installations
    salute = mcp.salute()
    salute["per_installazione"] = {
        inst.name: {
            "vede": mcp.schemi_visibili(inst.strumenti),
            "esclusi": mcp.esclusi_per(inst.strumenti),
        }
        for inst in registry.active
    }
    return salute


@router.get("/documenti/{nome}")
async def documento(nome: str, request: Request):
    """Un PDF del pack, per chi apre una citazione. Solo i file che il pack
    dichiara in documenti.json: nessun altro file del pack si legge da qui."""
    from fastapi.responses import FileResponse

    from ..sources.documenti import dichiarato

    percorso = dichiarato(request.app.state.pack, nome)
    if percorso is None:
        raise HTTPException(status_code=404, detail="Documento non trovato.")
    return FileResponse(percorso, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{nome}"'})


@router.get("/health")
async def health(request: Request):
    registry: InstallationRegistry = request.app.state.installations
    config = settings()
    return {
        "status": "ok",
        "model": config.llm_model or "(quello caricato dal servizio)",
        # Il profilo di modelli.json, se il modello si sceglie per nome.
        "profilo": config.modello or None,
        "llm_base_url": config.llm_base_url,
        "sse_contract": SSE_CONTRACT_VERSION,
        # Quale chatbot e' questo: la piattaforma e' una, i pack molti.
        "pack": nome_pack(request.app.state.pack) if getattr(request.app.state, "pack", None) else None,
        "installations": len(registry.active),
        "pagine": len(getattr(request.app.state, "indice", None).pagine)
        if getattr(request.app.state, "indice", None)
        else 0,
        "sezioni": len(request.app.state.indice.argomenti)
        if getattr(request.app.state, "indice", None)
        else 0,
        "separate": len(request.app.state.indice.separate)
        if getattr(request.app.state, "indice", None)
        else 0,
        "contesto_caricato": getattr(request.app.state, "contesto_caricato", None),
        "contesto_minimo": config.contesto_minimo,
        # Gli strumenti: quali server rispondono, cosa espongono, cosa e'
        # negato e perche'. Un servizio che parla con l'esterno deve far
        # vedere con chi parla, e ogni installazione cosa vede.
        "strumenti": _strumenti_salute(request),
        # Un prompt senza limiti clinici che finisce in produzione per
        # distrazione, in questo dominio, e' un incidente: si deve vedere da
        # fuori, e non si deduce da una costante ma dal pack caricato.
        "prompt": COMPLETO if _guardrail(request) else SENZA_GUARDRAIL,
        "guardrail": [r.nome for r in _guardrail(request)],
        # Per intero, non un si'/no: e' la riga che ogni risposta consegna a
        # chi legge, e si deve poter leggere da fuori senza aprire il pack.
        "avvertenza": getattr(
            getattr(request.app.state, "wiki_config", None), "avvertenza", ""
        ),
        # Anche questa per intero: e' cio' che legge chi sta male quando la
        # risposta del modello e' stata scartata.
        "ripiego": getattr(
            getattr(request.app.state, "wiki_config", None), "ripiego", ""
        ),
        # Cio' che il widget mostra in «Informazioni e privacy», per intero.
        **_informazioni(request),
    }


def _informazioni(request: Request) -> dict:
    """La privacy breve, il collegamento, il testo in piu', e dove girano i
    modelli: cio' che chi scrive deve poter leggere in ogni momento.

    I modelli si leggono dai profili a ogni richiesta, non dal pack:
    cambiando profilo dalla pagina Modello, il widget lo dice alla volta
    dopo. Solo a cosa serve, chi lo fa girare e dove: il profilo, il suo
    indirizzo e la chiave non escono. Un modello che non lo dice resta
    nell'elenco, vuoto: il widget lo salta, ma sa che la wiki ne ha uno suo.
    """
    wiki = getattr(request.app.state, "wiki_config", None)
    testi = dict(getattr(wiki, "informazioni", {}) or {})
    link = testi.get("privacy_link", "")
    try:
        modelli = dove_girano(settings())
    except ProfiloMancante:
        modelli = []
    return {
        "informazioni": {
            "privacy": testi.get("privacy", ""),
            # Un segnaposto non ancora riempito non diventa un collegamento.
            "privacy_link": link if link.startswith(("https://", "http://")) and "[[" not in link else "",
            "altro": testi.get("altro", ""),
        },
        "modelli": [
            {"uso": m["uso"], "fornitore": m["fornitore"], "paese": m["paese"]}
            for m in modelli
        ],
    }


@router.get("/benvenuto")
async def benvenuto(
    request: Request,
    installation: Installation = Depends(resolve_installation),
):
    """Cosa si legge prima di scrivere: il saluto e l'avvertenza, e cio' che
    sta nella pagina «Informazioni e privacy» del widget.

    L'avvertenza stava in fondo a ogni risposta. Ripetuta a ogni messaggio
    smette di essere letta dopo il secondo, e chi legge si abitua a saltarla:
    detta una volta, all'inizio, resta una cosa che si e' letta davvero.

    Sta qui e non dentro il widget perche' e' del pack: chi pubblica decide
    cosa dire, senza ricompilare niente.
    """
    wiki = getattr(request.app.state, "wiki_config", None)
    return {
        "saluto": getattr(wiki, "saluto", "") or "Ciao. Scrivimi pure una domanda.",
        "avvertenza": getattr(wiki, "avvertenza", ""),
        # Nome, colori e pulsante del widget: del pack, e un data-* sullo
        # script del sito li puo' cambiare.
        "aspetto": dict(getattr(wiki, "aspetto", {}) or {}),
        # Le domande iniziali, bottoni sotto il saluto.
        "domande": list(getattr(wiki, "domande", ()) or ()),
        # La pagina «Informazioni e privacy» del widget.
        **_informazioni(request),
    }


@router.post("/reload")
async def reload(
    request: Request,
    installation: Installation = Depends(resolve_installation),
):
    """Rilegge la wiki senza riavviare il servizio.

    La wiki cambia quando gira un ingest, cioe' fuori dal servizio: rileggere
    centocinquanta file a ogni domanda sarebbe spreco, ma riavviare per
    pubblicare una pagina sarebbe un attrito che finirebbe per non farla
    pubblicare.
    """
    indice = ricarica_wiki(request.app.state)
    log.info(
        "ricaricata da '%s': %d pagine, %d sezioni, %d racconti",
        installation.name, len(indice.pagine), len(indice.argomenti), len(indice.separate),
    )
    return {
        "pagine": len(indice.pagine),
        "sezioni": len(indice.argomenti),
        "separate": len(indice.separate),
    }


def ricarica_wiki(stato) -> "Indice":
    """L'indice riletto dalla wiki su disco, e il recupero che lo usa."""
    indice = costruisci(stato.wiki_config)
    recupero = Recupero(indice, stato.wiki_config, stato.sources, stato.site)
    stato.indice = indice
    stato.recupero = recupero
    stato.agent.recupero = recupero
    return indice


@router.post("/feedback", status_code=204)
async def feedback(
    request: Request,
    payload: Feedback,
    installation: Installation = Depends(resolve_installation),
):
    """Il pollice su o giu' sotto una risposta.

    Porta l'id del turno e il valore, e nient'altro: ne' la domanda ne' la
    risposta, che in questa fase non si registrano. Il log del server ha gia'
    una riga per turno con lo stesso id; il registro delle conversazioni
    della Fase 9 li terra' insieme.
    """
    log.info("feedback turno %s da '%s': %s", payload.turno[:8], installation.name, payload.valore)
    registro = getattr(request.app.state, "registro", None)
    if registro is not None:
        registro.feedback(payload.turno, payload.valore)


def _moduli(request: Request) -> Moduli:
    moduli = getattr(request.app.state, "moduli", None)
    if moduli is None:
        moduli = request.app.state.moduli = Moduli()
    return moduli


@router.post("/azione/conferma")
async def conferma(
    request: Request,
    payload: Conferma,
    installation: Installation = Depends(resolve_installation),
):
    """La persona ha controllato il modulo e preme «Manda».

    Il codice controlla il gettone e i campi, e solo allora manda. Un errore
    nei campi lascia il gettone valido: la persona corregge e riprova.
    """
    moduli = _moduli(request)
    try:
        dati = moduli.leggi(payload.token, payload.session_id)
    except GettoneNonValido as exc:
        return JSONResponse({"ok": False, "messaggio": f"Non posso mandarlo: {exc}."}, status_code=409)
    nome = dati["a"]
    mcp = getattr(request.app.state, "mcp", None)
    azione = mcp.azione_di(nome) if mcp else None
    ammessi = installation.strumenti
    if azione is None or (ammessi is not None and nome not in ammessi):
        return JSONResponse({"ok": False, "messaggio": "Questo modulo non è più disponibile."}, status_code=409)
    valori, errori = valida(payload.valori, azione.campi)
    if errori:
        return JSONResponse({"ok": False, "errori": errori,
                             "messaggio": "Controlla i campi segnati."}, status_code=422)
    config = settings()
    registro = getattr(request.app.state, "registro", None)
    pack = getattr(request.app.state, "pack", None)
    msg = componi(
        mittente=config.smtp_mittente or "chatbot@localhost",
        destinatario=azione.destinatario,
        prefisso=azione.oggetto_prefisso,
        campi=azione.campi,
        valori=valori,
        chatbot=(getattr(request.app.state, "wiki_config", None).aspetto.get("nome")
                 if getattr(request.app.state, "wiki_config", None) else "") or "knobot",
    )
    try:
        await manda(msg, config, config.log_path / (nome_pack(pack) if pack else "pack") / "posta")
    except InvioFallito as exc:
        log.warning("azione %s non mandata: %s", nome, exc)
        if registro is not None:
            registro.azione(dati["t"], nome, "errore")
        return JSONResponse({"ok": False, "messaggio": "Il messaggio non è partito: riprova fra poco."},
                            status_code=502)
    moduli.consuma(payload.token)
    log.info("azione %s mandata per '%s'", nome, installation.name)
    if registro is not None:
        registro.azione(dati["t"], nome, "inviata")
    return {"ok": True, "messaggio": "Messaggio mandato. Ti risponderanno all'indirizzo che hai scritto."}


@router.post("/chat")
async def chat(
    request: Request,
    payload: ChatRequest,
    installation: Installation = Depends(resolve_installation),
):
    agent: Agent = request.app.state.agent
    session_id = payload.session_id or uuid.uuid4().hex
    turn_id = uuid.uuid4().hex
    messages = [message.model_dump() for message in payload.messages]

    log.info("turno %s da '%s'", turn_id[:8], installation.name)

    traccia = Traccia()

    async def stream():
        # `meta` per primo, sempre: il client deve poter agganciare il turno
        # anche se subito dopo arriva un errore.
        yield events.encode(events.meta(session_id, turn_id))
        closed = False
        # Cio' che il widget ha ricevuto, per il registro.
        risposta: list[str] = []
        esito = "errore"
        esito_modulo = False
        try:
            ammessi = list(installation.strumenti) if installation.strumenti is not None else None
            async for event in agent.run(messages, traccia, strumenti_ammessi=ammessi):
                if event["type"] in events.TERMINAL:
                    if closed:
                        continue  # un turno si chiude una volta sola
                    closed = True
                    if event["type"] == "done":
                        esito = "ripiego" if traccia.ripiego else "risposta"
                        if esito_modulo:
                            esito = "modulo"
                elif event["type"] == "token":
                    risposta.append(str(event.get("text", "")))
                elif event["type"] == "modulo":
                    # Il gettone lega la conferma a questa sessione e a
                    # questo turno: il motore non lo conosce, lo aggiunge qui.
                    event = {**event, "token": _moduli(request).emetti(session_id, turn_id, event["azione"])}
                    esito_modulo = True
                yield events.encode(event)
            log.info(
                "turno %s: visibili %d | strumenti %s | pagine %s | rimedi %d%s",
                turn_id[:8],
                len(request.app.state.mcp.schemi_per(ammessi))
                if getattr(request.app.state, "mcp", None) else 0,
                " → ".join(traccia.strumenti) or "(nessuno)",
                ", ".join(sorted(traccia.pagine_lette)) or "(nessuna)",
                traccia.rimedi,
                # Il motivo del rimedio: senza, un turno che collassa in
                # «non riesco a darti una risposta verificabile» non dice
                # perche', ed e' il difetto piu' difficile da inseguire.
                (" | " + " ; ".join(traccia.motivi)) if traccia.motivi else "",
            )
        except Exception as exc:  # noqa: BLE001 - meglio un errore leggibile di un flusso troncato
            log.exception("errore durante la generazione")
            if not closed:
                closed = True
                yield events.encode(
                    events.error("internal", f"Errore interno del servizio: {exc}")
                )
        finally:
            if not closed:
                # Il generatore e' finito senza chiudere il turno: senza questo
                # il widget resterebbe in attesa all'infinito.
                yield events.encode(
                    events.error("internal", "Il turno si e' interrotto senza una risposta.")
                )
            registro = getattr(request.app.state, "registro", None)
            if registro is not None:
                registro.turno(
                    sessione=session_id,
                    turno=turn_id,
                    installazione=installation.name,
                    modello=settings().llm_model,
                    domanda=next(
                        (m["content"] for m in reversed(messages) if m["role"] == "user"), ""
                    ),
                    risposta="".join(risposta),
                    esito=esito,
                    traccia=traccia,
                )

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Impedisce a nginx di bufferizzare la risposta e annullare lo
            # streaming una volta dietro il reverse proxy.
            "X-Accel-Buffering": "no",
        },
    )
