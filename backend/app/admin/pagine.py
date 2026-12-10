"""Le pagine del cruscotto, sotto /admin.

Generate dal backend con Jinja2: nessun build, nessuna app separata. Ogni
pagina, tranne l'accesso, vuole una sessione: senza, si torna all'accesso.
Il cruscotto non usa il token pubblico delle installazioni: quello sta nelle
pagine dei siti, qui si leggono conversazioni di pazienti.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..archivio import nome_pack
from ..config import ProfiloMancante, dove_girano, settings, settings_wiki
from ..installations import QUOTA_MASSIMA, InstallazioneNonValida
from ..api import events
from . import conoscenza, conversazioni, grafo, il_pack, interessati, modello, prompt, prova, redazione, sorgenti, statistiche, strumenti
from ..registro import valutazione
from ..pack import CONTRASTO_MINIMO
from ..azioni import campi as campi_azione
from .sicurezza import COOKIE, DURATA_SESSIONE_S, Tentativi, crea_sessione, leggi_sessione, verifica_password

log = logging.getLogger("knobot")

QUI = Path(__file__).parent
templates = Jinja2Templates(directory=QUI / "templates")
router = APIRouter(prefix="/admin")


def monta(app: FastAPI) -> None:
    app.mount("/admin/static", StaticFiles(directory=QUI / "static"), name="admin-static")
    app.state.tentativi = Tentativi()
    app.include_router(router)


def _configurato() -> bool:
    c = settings()
    return bool(c.admin_utente and c.admin_password_hash and c.admin_segreto)


def amministratore(request: Request) -> str:
    """Chi e' collegato. Senza una sessione valida, all'accesso."""
    utente = leggi_sessione(request.cookies.get(COOKIE), settings().admin_segreto)
    if not utente or utente != settings().admin_utente:
        raise HTTPException(status_code=303, headers={"Location": "/admin/accesso"})
    return utente


def pagina(request: Request, nome: str, **dati) -> HTMLResponse:
    """Una pagina con il contesto comune: il pack e il profilo del modello."""
    c = settings()
    return templates.TemplateResponse(
        request,
        nome,
        {"pack": nome_pack(c.pack_path), "profilo": c.modello, "modello": c.llm_model,
         # Il nome del chatbot e' quello che si legge nel widget; senza, la
         # cartella del pack.
         "chatbot": (getattr(getattr(request.app.state, "wiki_config", None), "aspetto", None) or {}).get("nome")
                    or nome_pack(c.pack_path),
         **dati},
    )


# ---------- accesso ----------

@router.get("/accesso", response_class=HTMLResponse)
async def accesso(request: Request, errore: str = ""):
    if not _configurato():
        return pagina(request, "non_configurato.html")
    return pagina(request, "accesso.html", errore=errore)


@router.post("/accesso")
async def entra(request: Request):
    if not _configurato():
        return RedirectResponse("/admin/accesso", status_code=303)
    tentativi: Tentativi = request.app.state.tentativi
    attesa = tentativi.attesa()
    if attesa:
        return pagina(
            request, "accesso.html",
            errore=f"Troppi tentativi sbagliati: riprova fra {attesa} secondi.",
        )
    campi = parse_qs((await request.body()).decode())
    utente = (campi.get("utente") or [""])[0].strip()
    password = (campi.get("password") or [""])[0]
    c = settings()
    if utente != c.admin_utente or not verifica_password(password, c.admin_password_hash):
        tentativi.sbagliato()
        log.warning("cruscotto: accesso rifiutato")
        return pagina(request, "accesso.html", errore="Nome o password sbagliati.")
    tentativi.riuscito()
    risposta = RedirectResponse("/admin", status_code=303)
    risposta.set_cookie(
        COOKIE,
        crea_sessione(utente, c.admin_segreto),
        max_age=DURATA_SESSIONE_S,
        httponly=True,
        samesite="strict",
        # Fuori da localhost si arriva in https, e il cookie non deve
        # viaggiare in chiaro.
        secure=request.url.scheme == "https",
        path="/admin",
    )
    log.info("cruscotto: accesso di %s", utente)
    return risposta


@router.post("/esci")
async def esci():
    risposta = RedirectResponse("/admin/accesso", status_code=303)
    risposta.delete_cookie(COOKIE, path="/admin")
    return risposta


# ---------- inizio ----------

def _pollici(righe: list[dict], oggi: str, valore: str) -> int:
    """I pollici di oggi con quel valore, l'ultimo per turno: chi cambia idea
    conta una volta sola."""
    ultimo: dict[str, str] = {}
    for r in righe:
        if r.get("tipo") == "feedback" and str(r.get("quando", "")).startswith(oggi):
            ultimo[r.get("turno", "")] = r.get("valore", "")
    return sum(1 for v in ultimo.values() if v == valore)

@router.get("", response_class=HTMLResponse)
async def inizio(request: Request, utente: str = Depends(amministratore)):
    registro = getattr(request.app.state, "registro", None)
    oggi = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    righe = registro.righe(giorni=0) if registro else []
    turni = [r for r in righe if r.get("tipo") == "turno" and str(r.get("quando", "")).startswith(oggi)]
    c = settings()
    return pagina(
        request,
        "inizio.html",
        utente=utente,
        turni_oggi=len(turni),
        ripieghi_oggi=sum(1 for r in turni if r.get("esito") == "ripiego"),
        riprovati_oggi=sum(1 for r in turni if r.get("attese")),
        pollici_su=_pollici(righe, oggi, "su"),
        pollici_giu=_pollici(righe, oggi, "giu"),
        da_riempire=len(il_pack.da_riempire(_pack(request))),
        avvisi_mancanti=_avvisi_mancanti(request, c),
        ragionamento={
            "scelta": c.llm_ragiona_scelta,
            "risposta": c.llm_ragiona_risposta,
            "wiki": c.llm_ragiona_wiki,
        },
    )


def _avvisi_mancanti(request: Request, config) -> list:
    from ..avvisi import mancanti
    from ..wiki.config import WikiConfig

    wiki = getattr(request.app.state, "wiki_config", None)
    if wiki is None:
        try:
            wiki = WikiConfig.load(_pack(request) / "pack.json")
        except (OSError, ValueError, KeyError):
            return []
    return mancanti(wiki, config)


# ---------- i prompt ----------

def _pack(request: Request) -> Path:
    return getattr(request.app.state, "pack", None) or settings().pack_path


def _pagina_prompt(request: Request, utente: str, **dati) -> HTMLResponse:
    pack = _pack(request)
    voci = prompt.elenco(pack)
    sistema, peso = prompt.composto(pack)
    return pagina(
        request,
        "prompt.html",
        utente=utente,
        passi=prompt.per_passo(voci),
        di_partenza={v.id: t for v in voci if v.modificabile and (t := prompt.di_partenza(v.id))},
        aperto=_passo_di(voci, dati.get("errore_id") or dati.get("salvato")),
        composto=sistema,
        peso=peso,
        tetto=prompt.TETTO_PROMPT,
        **dati,
    )


def _passo_di(voci: list, id: str | None) -> str:
    """Il passo da aprire: quello del prompt appena salvato o rifiutato."""
    return next((v.passo for v in voci if v.id == id), "risposta")


@router.get("/prompt", response_class=HTMLResponse)
async def prompt_elenco(request: Request, salvato: str = "", utente: str = Depends(amministratore)):
    return _pagina_prompt(request, utente, salvato=salvato)


@router.post("/prompt/{id}")
async def prompt_salva(id: str, request: Request, utente: str = Depends(amministratore)):
    campi = parse_qs((await request.body()).decode(), keep_blank_values=True)
    testo = (campi.get("testo") or [""])[0]
    pack = _pack(request)
    try:
        prompt.salva(pack, id, testo)
    except KeyError:
        raise HTTPException(status_code=404, detail="Questo prompt non si cambia da qui.")
    except prompt.NonSalvato as exc:
        log.info("cruscotto: prompt %s non salvato: %s", id, exc)
        return _pagina_prompt(
            request, utente, errore_id=id, problemi=exc.problemi, bozza=testo,
        )
    prompt.ricarica(request.app.state, pack)
    log.info("cruscotto: %s ha cambiato il prompt %s", utente, id)
    return RedirectResponse(f"/admin/prompt?salvato={id}#{id}", status_code=303)


@router.post("/prompt/comune/{nome}")
async def prompt_comune(nome: str, request: Request, utente: str = Depends(amministratore)):
    accesa = _campi(await request.body()).get("accesa") == "si"
    pack = _pack(request)
    try:
        prompt.comune(pack, nome, accesa)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è una regola comune con questo nome.")
    except prompt.NonSalvato as exc:
        return _pagina_prompt(request, utente, errore_id=f"comune:{nome}", problemi=exc.problemi)
    prompt.ricarica(request.app.state, pack)
    log.info("cruscotto: %s ha %s la regola comune %s", utente, "acceso" if accesa else "spento", nome)
    return RedirectResponse(f"/admin/prompt?salvato=comune:{nome}#comune:{nome}", status_code=303)


# ---------- la domanda di prova ----------

@router.get("/prova", response_class=HTMLResponse)
async def prova_pagina(request: Request, utente: str = Depends(amministratore)):
    return pagina(request, "prova.html", utente=utente, passi=prova.PASSI)


@router.post("/prova")
async def prova_turno(request: Request, utente: str = Depends(amministratore)):
    try:
        domanda = str((await request.json()).get("domanda", "")).strip()
    except ValueError:
        domanda = ""
    if not domanda:
        raise HTTPException(status_code=422, detail="Scrivi una domanda.")
    agente = request.app.state.agent
    log.info("cruscotto: domanda di prova di %s", utente)

    async def flusso():
        try:
            async for evento in prova.prova(agente, domanda[:2000]):
                yield events.encode(evento)
        except Exception as exc:  # noqa: BLE001 - la pagina deve vedere l'errore
            log.exception("cruscotto: la domanda di prova si e' interrotta")
            yield events.encode(events.error("internal", f"Errore interno: {exc}"))

    return StreamingResponse(
        flusso(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- le installazioni ----------

def _pagina_installazioni(request: Request, utente: str, **dati) -> HTMLResponse:
    registro = request.app.state.installations
    return pagina(request, "installazioni.html", utente=utente,
                  installazioni=registro.tutte, quota_massima=QUOTA_MASSIMA, **dati)


def _origini(testo: str) -> list[str]:
    return [o for o in testo.replace(",", "\n").splitlines() if o.strip()]


def _quota(testo: str) -> int:
    try:
        return int(testo.strip())
    except ValueError:
        return 0


@router.get("/installazioni", response_class=HTMLResponse)
async def installazioni_pagina(request: Request, fatto: str = "",
                               utente: str = Depends(amministratore)):
    return _pagina_installazioni(request, utente, fatto=fatto)


@router.post("/installazioni")
async def installazioni_crea(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        nuova = request.app.state.installations.crea(
            campi.get("nome", ""), _origini(campi.get("origini", "")), _quota(campi.get("quota", "")))
    except InstallazioneNonValida as exc:
        return _pagina_installazioni(request, utente, errore=str(exc), nuova=campi)
    log.info("cruscotto: %s ha creato l'installazione %s", utente, nuova.name)
    return RedirectResponse("/admin/installazioni?fatto=creata", status_code=303)


@router.post("/installazioni/cambia")
async def installazioni_cambia(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    registro = request.app.state.installations
    try:
        registro.cambia(campi.get("token", ""), campi.get("nome", ""),
                        _origini(campi.get("origini", "")), _quota(campi.get("quota", "")))
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un'installazione con questo token.")
    except InstallazioneNonValida as exc:
        return _pagina_installazioni(request, utente, errore=str(exc), errore_di=campi.get("token"))
    log.info("cruscotto: %s ha cambiato l'installazione %s", utente, campi.get("nome", ""))
    return RedirectResponse("/admin/installazioni?fatto=cambiata", status_code=303)


@router.post("/installazioni/accesa")
async def installazioni_accesa(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    acceso = campi.get("acceso") == "si"
    try:
        request.app.state.installations.accendi(campi.get("token", ""), acceso)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un'installazione con questo token.")
    log.info("cruscotto: %s ha %s un'installazione", utente, "acceso" if acceso else "spento")
    return RedirectResponse(f"/admin/installazioni?fatto={'accesa' if acceso else 'spenta'}", status_code=303)


# ---------- il widget ----------

def _installazione(request: Request, nome: str):
    attive = request.app.state.installations.active
    return attive, next((i for i in attive if i.name == nome), attive[0] if attive else None)


@router.get("/widget/sito", response_class=HTMLResponse)
async def widget_sito(request: Request, installazione: str = "",
                      utente: str = Depends(amministratore)):
    """La pagina finta di un sito, con il widget sopra: com'era sulla porta
    di sviluppo del widget, ma servita dal backend."""
    _, scelta = _installazione(request, installazione)
    if scelta is None or not settings().widget_path.is_file():
        return RedirectResponse("/admin/widget", status_code=303)
    base = str(request.base_url).rstrip("/")
    return pagina(request, "sito_finto.html",
                  init={"apiUrl": base, "token": scelta.token})


INDIRIZZO = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d{1,5})?(?:/[A-Za-z0-9._~/-]*)?")


def _pagina_widget(request: Request, utente: str, installazione: str = "", **dati) -> HTMLResponse:
    attive, scelta = _installazione(request, installazione)
    qui = str(request.base_url).rstrip("/")
    pubblico = settings().backend_url_pubblico.rstrip("/")
    base = pubblico or qui
    snippet = init = None
    codici = []
    if scelta is not None:
        snippet = (f'<script src="{base}/widget/knobot.js" data-api-url="{base}"\n'
                   f'        data-token="{scelta.token}" defer></script>')
        codici = [
            ("Il pulsante in basso a destra",
             "Per un sito: si incolla nelle pagine, prima di </body>.",
             snippet),
            ("Dentro una pagina",
             "Per una pagina dedicata all'assistente: la chat sta nel riquadro, "
             "senza pulsante. Il riquadro deve avere un'altezza.",
             f'<div id="assistente" style="height: 70vh"></div>\n'
             f'<script src="{base}/widget/knobot.js" data-api-url="{base}"\n'
             f'        data-token="{scelta.token}" data-container="#assistente" defer></script>'),
            ("Dentro un'applicazione (React, Vue)",
             "Quando la pagina si disegna da sé: lo script si carica una volta, "
             "e Knobot.init si chiama dopo che il riquadro #assistente è comparso. "
             "Tornando sulla pagina, la stessa chiamata sposta la chat nel riquadro nuovo.",
             f'<script src="{base}/widget/knobot.js"></script>\n\n'
             f'window.Knobot.init({{\n'
             f'  apiUrl: "{base}",\n'
             f'  token: "{scelta.token}",\n'
             f'  container: "#assistente",\n'
             f'}});'),
        ]
        # Il widget di questa pagina parla con il backend da qui, non
        # dall'indirizzo pubblico: e' la stessa origine, e non serve altro.
        init = {"apiUrl": qui, "token": scelta.token}
    return pagina(request, "widget.html", utente=utente, installazioni=attive,
                  scelta=scelta, base=base, pubblico=pubblico, codici=codici, init=init,
                  aspetto=il_pack.aspetto(_pack(request)), contrasto_minimo=CONTRASTO_MINIMO,
                  compilato=settings().widget_path.is_file(), **dati)


@router.get("/widget", response_class=HTMLResponse)
async def widget_pagina(request: Request, installazione: str = "", fatto: str = "",
                        utente: str = Depends(amministratore)):
    """Il widget servito dal backend, il suo aspetto, e il codice per
    incollarlo in un sito.

    Il token di un'installazione e' pubblico (sta nelle pagine dei siti), ma
    qui si mostra solo dentro la sessione: e' il cruscotto a sceglierlo.
    """
    return _pagina_widget(request, utente, installazione, fatto=fatto)


@router.post("/widget/aspetto")
async def widget_aspetto(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        il_pack.salva_aspetto(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        return _pagina_widget(request, utente, campi.get("installazione", ""),
                              problemi_aspetto=exc.problemi, aspetto_scritto=campi)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato l'aspetto del widget", utente)
    return RedirectResponse("/admin/widget?fatto=aspetto#aspetto", status_code=303)


@router.post("/widget/indirizzo")
async def widget_indirizzo(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    indirizzo = campi.get("indirizzo", "").strip().rstrip("/")
    if indirizzo and not INDIRIZZO.fullmatch(indirizzo):
        return _pagina_widget(request, utente, campi.get("installazione", ""),
                              errore_indirizzo="L'indirizzo si scrive come https://chat.sito.it, con il protocollo.")
    try:
        modello.scrivi_variabile(modello.ENV, "BACKEND_URL_PUBBLICO", indirizzo)
    except modello.NonFatto as exc:
        return _pagina_widget(request, utente, errore_indirizzo=str(exc))
    os.environ["BACKEND_URL_PUBBLICO"] = indirizzo
    settings.cache_clear()
    log.info("cruscotto: %s ha cambiato l'indirizzo pubblico del backend", utente)
    return RedirectResponse("/admin/widget?fatto=indirizzo#codice", status_code=303)


# ---------- il chatbot ----------

def _pagina_chatbot(request: Request, utente: str, **dati) -> HTMLResponse:
    pack = _pack(request)
    config = settings()
    try:
        modelli = dove_girano(config)
    except ProfiloMancante:
        modelli = []
    return pagina(request, "chatbot.html", utente=utente, testi=il_pack.testi(pack),
                  avvisi=il_pack.avvisi(pack), modelli=modelli, log_giorni=config.log_giorni,
                  da_riempire=il_pack.da_riempire(pack), parametri=il_pack.parametri(pack),
                  vocabolario=il_pack.vocabolario(pack), sinonimi=il_pack.sinonimi(pack), **dati)


@router.get("/chatbot", response_class=HTMLResponse)
async def chatbot_pagina(request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    """Cosa si legge prima e dopo una risposta, la lingua, e cosa resta da
    riempire in un pack nuovo."""
    return _pagina_chatbot(request, utente, fatto=fatto)


@router.post("/chatbot/testi")
async def chatbot_testi(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        il_pack.salva_testi(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        return _pagina_chatbot(request, utente, problemi=exc.problemi, scritto=campi)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato i testi del chatbot", utente)
    return RedirectResponse("/admin/chatbot?fatto=testi#testi", status_code=303)


# ---------- il pack intero ----------

@router.get("/pack.zip")
async def pack_scarica(request: Request, utente: str = Depends(amministratore)):
    """Il pack com'e' adesso, wiki compresa: per riportarlo sul computer di
    chi lo cura, o per tenerne una copia prima di cambiarlo."""
    import tempfile

    from starlette.background import BackgroundTask

    from ..archivio import archivia

    pack = _pack(request)
    fd, nome = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    archivia(pack, Path(nome))
    giorno = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log.info("cruscotto: %s ha scaricato il pack", utente)
    return FileResponse(nome, media_type="application/zip", filename=f"{nome_pack(pack)}-{giorno}.zip",
                        background=BackgroundTask(os.unlink, nome))


@router.post("/chatbot/pack")
async def pack_importa(request: Request, utente: str = Depends(amministratore)):
    """Un pack nuovo da un archivio, preparato sul computer di chi lo cura.

    Solo su un server con la cartella dati: in sviluppo il pack e' la
    cartella del suo repository, e sostituirla toglierebbe anche la storia
    di git. Il pack di prima resta come archivio accanto, e il servizio
    riparte per caricare quello nuovo come a ogni avvio.
    """
    import tempfile

    from ..archivio import ArchivioNonValido, archivia, scompatta
    from ..config import cartella_dati
    from .prima_configurazione import _riavvia

    dati = cartella_dati()
    if dati is None:
        return _pagina_chatbot(request, utente, problemi_pack=[
            "Si importa solo sul server, con la cartella dati: qui il pack è la cartella del suo repository."])
    modulo = await request.form()
    archivio = modulo.get("pack")
    if archivio is None or isinstance(archivio, str) or not getattr(archivio, "filename", ""):
        return _pagina_chatbot(request, utente, problemi_pack=["Scegli l'archivio .zip del pack."])
    pack = _pack(request)
    fd, provvisorio = tempfile.mkstemp(dir=dati, prefix=".pack-caricato.", suffix=".zip")
    try:
        with os.fdopen(fd, "wb") as f:
            while pezzo := await archivio.read(1024 * 1024):
                f.write(pezzo)
        precedente = dati / "pack-precedente.zip"
        archivia(pack, precedente)
        scompatta(Path(provvisorio), pack)
    except ArchivioNonValido as exc:
        return _pagina_chatbot(request, utente, problemi_pack=[str(exc)])
    finally:
        Path(provvisorio).unlink(missing_ok=True)
    log.info("cruscotto: %s ha importato un pack nuovo; il servizio riparte", utente)
    (getattr(request.app.state, "riavvia", None) or _riavvia)()
    return _pagina_chatbot(request, utente, fatto="pack")


@router.post("/chatbot/avvisi")
async def chatbot_avvisi(request: Request, utente: str = Depends(amministratore)):
    """L'avvertenza e la pagina Informazioni del widget."""
    campi = _campi(await request.body())
    try:
        il_pack.salva_avvisi(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        return _pagina_chatbot(request, utente, problemi_avvisi=exc.problemi, avvisi_scritti=campi)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato gli avvisi del chatbot", utente)
    return RedirectResponse("/admin/chatbot?fatto=avvisi#avvisi", status_code=303)


@router.post("/chatbot/parametri")
async def chatbot_parametri(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        il_pack.salva_parametri(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        return _pagina_chatbot(request, utente, problemi_parametri=exc.problemi, parametri_scritti=campi)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato i parametri della ricerca", utente)
    return RedirectResponse("/admin/chatbot?fatto=parametri#parametri", status_code=303)


@router.post("/chatbot/sinonimi")
async def chatbot_sinonimi(request: Request, utente: str = Depends(amministratore)):
    testo = _campi(await request.body()).get("sinonimi", "")
    try:
        il_pack.salva_sinonimi(_pack(request), testo)
    except il_pack.NonSalvato as exc:
        return _pagina_chatbot(request, utente, problemi_sinonimi=exc.problemi, sinonimi_scritti=testo)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato i sinonimi della ricerca", utente)
    return RedirectResponse("/admin/chatbot?fatto=sinonimi#sinonimi", status_code=303)


@router.post("/chatbot/vocabolario")
async def chatbot_vocabolario(request: Request, utente: str = Depends(amministratore)):
    testo = _campi(await request.body()).get("vocabolario", "")
    try:
        il_pack.salva_vocabolario(_pack(request), testo)
    except il_pack.NonSalvato as exc:
        return _pagina_chatbot(request, utente, problemi_vocabolario=exc.problemi, vocabolario_scritto=testo)
    log.info("cruscotto: %s ha cambiato il vocabolario", utente)
    return RedirectResponse("/admin/chatbot?fatto=vocabolario#vocabolario", status_code=303)


# ---------- i casi del banco ----------

def _pagina_casi(request: Request, utente: str, **dati) -> HTMLResponse:
    from ..agent.misura import leggi_casi

    pack = _pack(request)
    file = pack / il_pack.CASI
    return pagina(request, "casi.html", utente=utente,
                  testo=dati.pop("scritto", None) or il_pack.casi(pack),
                  quanti=len(leggi_casi(file)) if file.is_file() else 0,
                  occupato=_lavori(request).occupato, **dati)


@router.get("/casi", response_class=HTMLResponse)
async def casi_pagina(request: Request, fatto: str = "", dal_turno: str = "",
                      utente: str = Depends(amministratore)):
    """Le domande su cui il banco misura il chatbot, oltre ai casi delle regole.
    Con `dal_turno`, una riga nuova in fondo, presa da una conversazione:
    si rilegge e si salva, o si lascia."""
    if dal_turno:
        turno = next((t for t in conversazioni.turni(_righe(request)) if t.get("turno") == dal_turno), None)
        if turno is None:
            raise HTTPException(status_code=404, detail="Questo turno non c'è nel registro.")
        testo = il_pack.casi(_pack(request))
        riga = il_pack.caso_dal_turno(turno, testo)
        return _pagina_casi(request, utente, scritto=testo.rstrip("\n") + "\n" + riga + "\n", nuova=riga)
    return _pagina_casi(request, utente, fatto=fatto)


@router.post("/casi")
async def casi_salva(request: Request, utente: str = Depends(amministratore)):
    testo = _campi(await request.body()).get("testo", "")
    try:
        quanti = il_pack.salva_casi(_pack(request), testo)
    except il_pack.NonSalvato as exc:
        return _pagina_casi(request, utente, problemi=exc.problemi, scritto=testo)
    log.info("cruscotto: %s ha cambiato i casi del banco (%d)", utente, quanti)
    return RedirectResponse("/admin/casi?fatto=salvati", status_code=303)


# ---------- le regole ----------

def _pagina_regole(request: Request, utente: str, scritto: dict[str, str] | None = None,
                   **dati) -> HTMLResponse:
    # Cio' che si era scritto in una regola non salvata torna nel suo modulo.
    bozza = None if scritto is None else {
        "nome": scritto.get("nome", ""), "regola": scritto.get("regola", ""),
        "in_coda": scritto.get("in_coda") == "si", "casi": scritto.get("casi", ""),
        "rimanda": {"titolo": scritto.get("titolo", ""), "url": scritto.get("url", "")},
    }
    return pagina(request, "regole.html", utente=utente, regole=il_pack.regole(_pack(request)),
                  occupato=_lavori(request).occupato, bozza=bozza, **dati)


@router.get("/regole", response_class=HTMLResponse)
async def regole_pagina(request: Request, fatto: str = "", nome: str = "",
                        utente: str = Depends(amministratore)):
    """Le regole comuni del motore, accese o spente, e quelle del pack."""
    return _pagina_regole(request, utente, fatto=fatto, regola=nome)


def _dopo_le_regole(request: Request, utente: str, cosa: str, nome: str, ancora: str) -> RedirectResponse:
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha %s la regola %s", utente, cosa, nome)
    return RedirectResponse(f"/admin/regole?fatto={cosa}&nome={nome}#{ancora}", status_code=303)


@router.post("/regole/comune/{nome}")
async def regole_comune(nome: str, request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    accesa = campi.get("accesa") == "si"
    try:
        il_pack.salva_comune(_pack(request), nome, accesa, campi)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è una regola comune con questo nome.")
    except il_pack.NonSalvato as exc:
        return _pagina_regole(request, utente, problemi=exc.problemi, errore_di=f"comune-{nome}")
    return _dopo_le_regole(request, utente, "acceso" if accesa else "spento", nome, f"comune-{nome}")


@router.post("/regole/regola")
async def regole_salva(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    vecchio = campi.get("vecchio", "")
    try:
        nome = il_pack.salva_regola(_pack(request), vecchio, campi)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è una regola con questo nome.")
    except il_pack.NonSalvato as exc:
        return _pagina_regole(request, utente, problemi=exc.problemi,
                              errore_di=f"regola-{vecchio}" if vecchio else "nuova", scritto=campi)
    return _dopo_le_regole(request, utente, "salvato" if vecchio else "aggiunto", nome, f"regola-{nome}")


@router.post("/regole/togli")
async def regole_togli(request: Request, utente: str = Depends(amministratore)):
    nome = _campi(await request.body()).get("nome", "")
    try:
        il_pack.togli_regola(_pack(request), nome)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è una regola con questo nome.")
    except il_pack.NonSalvato as exc:
        return _pagina_regole(request, utente, problemi=exc.problemi, errore_di=f"regola-{nome}")
    return _dopo_le_regole(request, utente, "tolto", nome, "proprie")


@router.post("/regole/sposta")
async def regole_sposta(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    nome = campi.get("nome", "")
    try:
        il_pack.sposta_regola(_pack(request), nome, campi.get("verso") == "su")
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è una regola con questo nome.")
    except il_pack.NonSalvato as exc:
        return _pagina_regole(request, utente, problemi=exc.problemi, errore_di=f"regola-{nome}")
    return _dopo_le_regole(request, utente, "spostato", nome, f"regola-{nome}")


@router.post("/regole/banco")
async def regole_banco(request: Request, utente: str = Depends(amministratore)):
    """Il banco sui casi di una regola, o di tutte: lo stesso lavoro della
    pagina Conoscenza, che lo mostra mentre gira e ne tiene il rapporto."""
    nome = _campi(await request.body()).get("nome", "")
    pack = _pack(request)
    casi = il_pack.casi_da_misurare(pack, nome)
    if not casi:
        return _pagina_regole(request, utente, problemi=["nessun caso da misurare: la regola è spenta o non ne ha"],
                              errore_di=f"regola-{nome}" if nome else "")
    try:
        await _lavori(request).lancia("banco", conoscenza.ambiente(pack, settings().modello, settings().modello_wiki),
                                      ("--solo", *casi))
    except conoscenza.Occupato as exc:
        return _pagina_regole(request, utente, problemi=[f"sta già girando «{exc}»: aspetta che finisca"],
                              errore_di=f"regola-{nome}" if nome else "")
    log.info("cruscotto: %s misura %s", utente, f"la regola {nome}" if nome else "le regole")
    return RedirectResponse("/admin/conoscenza#in-corso", status_code=303)


# ---------- le sorgenti ----------

def _pagina_sorgenti(request: Request, utente: str, **dati) -> HTMLResponse:
    from ..sources import documenti

    pack = _pack(request)
    elenco = documenti.elenco(pack)
    backend = settings().backend_url_pubblico.rstrip("/")
    for d in elenco:
        d["apri"] = d.get("indirizzo") or (f"{backend}{documenti.PERCORSO}{d['file']}" if backend else "")
    return pagina(request, "sorgenti.html", utente=utente,
                  valori=dati.pop("scritto", None) or sorgenti.leggi(pack),
                  nature=sorgenti.NATURE, documenti=elenco, backend_pubblico=backend,
                  massimo_mb=documenti.DIMENSIONE_MAX // (1024 * 1024), **dati)


@router.get("/sorgenti", response_class=HTMLResponse)
async def sorgenti_pagina(request: Request, fatto: str = "", documento: str = "",
                          utente: str = Depends(amministratore)):
    """Da quale sito vengono le sorgenti, e come si classificano; e i PDF."""
    return _pagina_sorgenti(request, utente, fatto=fatto, caricato=documento)


@router.post("/sorgenti/documento")
async def sorgenti_documento(request: Request, nome: str = "", titolo: str = "", natura: str = "",
                             indirizzo: str = "", diritti: str = "", utente: str = Depends(amministratore)):
    """Un PDF, mandato come corpo della richiesta: le altre informazioni
    stanno nell'indirizzo. Cosi' non serve una libreria per i moduli con file."""
    from ..sources import documenti

    try:
        lunghezza = int(request.headers.get("content-length") or 0)
    except ValueError:
        lunghezza = 0
    if lunghezza > documenti.DIMENSIONE_MAX:
        raise HTTPException(status_code=413, detail=f"Il file è troppo grande: il massimo è "
                                                    f"{documenti.DIMENSIONE_MAX // (1024 * 1024)} MB.")
    if natura and natura not in sorgenti.NATURE:
        raise HTTPException(status_code=422, detail=f"«{natura}» non è una natura.")
    indirizzo = indirizzo.strip()
    if indirizzo and not re.fullmatch(r"https?://[^\s]+\.pdf(#.*)?", indirizzo, re.IGNORECASE):
        raise HTTPException(status_code=422, detail="L'indirizzo del PDF si scrive intero, "
                                                    "come https://www.sito.it/documento.pdf.")
    dati = await request.body()
    if not dati:
        raise HTTPException(status_code=422, detail="Nessun file: scegli un PDF.")
    try:
        esito = await asyncio.to_thread(
            documenti.aggiungi, _pack(request), nome, dati, titolo=titolo, natura=natura,
            indirizzo_pubblico=indirizzo, diritti=diritti, backend=settings().backend_url_pubblico)
    except (documenti.PdfIllegibile, documenti.NonImportabile) as exc:
        raise HTTPException(status_code=422, detail=f"Non importato: {exc}.")
    log.info("cruscotto: %s ha caricato un documento (%d pagine)", utente, esito.pagine)
    return JSONResponse({"file": esito.file, "titolo": esito.titolo, "pagine": esito.pagine,
                         "capitoli": esito.capitoli, "invariato": esito.invariato})


@router.post("/sorgenti/documento/togli")
async def sorgenti_documento_togli(request: Request, utente: str = Depends(amministratore)):
    from ..sources import documenti

    file = _campi(await request.body()).get("file", "")
    try:
        documenti.togli(_pack(request), file)
    except KeyError:
        raise HTTPException(status_code=404, detail="Questo documento non c'è.")
    log.info("cruscotto: %s ha tolto un documento", utente)
    return RedirectResponse("/admin/sorgenti?fatto=tolto#documenti", status_code=303)


@router.post("/sorgenti")
async def sorgenti_salva(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    if campi.get("azione") == "prova" and campi.get("origine") in ("sitemap", "elenco"):
        esito = await asyncio.to_thread(sorgenti.prova_pagine, _pack(request), campi)
        return _pagina_sorgenti(request, utente, scritto=campi, prova_pagine=esito)
    if campi.get("azione") == "prova":
        # La prova usa cio' che e' scritto nel modulo, anche se non e' salvato.
        tipi = [t for t in sorgenti._mappa(campi.get("types", ""), "", [], nature=False)] or ["posts", "pages"]
        esito = await asyncio.to_thread(sorgenti.prova, campi.get("site", ""), tipi)
        return _pagina_sorgenti(request, utente, scritto=campi, prova=esito,
                                classifica=_classifica(campi, esito))
    try:
        sorgenti.salva(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        return _pagina_sorgenti(request, utente, scritto=campi, problemi=exc.problemi)
    log.info("cruscotto: %s ha cambiato le sorgenti", utente)
    return RedirectResponse("/admin/sorgenti?fatto=salvato", status_code=303)


def _classifica(campi: dict[str, str], esito: dict) -> dict[str, str]:
    """Con le regole scritte nel modulo, la natura di ogni categoria trovata."""
    if "categorie" not in esito:
        return {}
    per_categoria = sorgenti._mappa(campi.get("nature_by_category", ""), "", [])
    return {nome: per_categoria.get(nome, "") for nome, _ in esito["categorie"]}


# ---------- le conversazioni ----------

def _righe(request: Request, giorni: int | None = None) -> list[dict]:
    registro = getattr(request.app.state, "registro", None)
    return registro.righe(giorni=giorni) if registro else []


@router.get("/conversazioni", response_class=HTMLResponse)
async def conversazioni_elenco(
    request: Request,
    giorni: int = 7,
    esito: str = "",
    pollice: str = "",
    testo: str = "",
    installazione: str = "",
    strumento: str = "",
    utente: str = Depends(amministratore),
):
    giorni = max(0, min(giorni, settings().log_giorni))
    esito = esito if esito in conversazioni.ESITI else ""
    pollice = pollice if pollice in conversazioni.POLLICI else ""
    tutti = conversazioni.turni(_righe(request, giorni))
    trovati = conversazioni.filtra(tutti, esito, pollice, testo, installazione, strumento)
    return pagina(
        request,
        "conversazioni.html",
        utente=utente,
        turni=trovati[: conversazioni.MASSIMO],
        trovati=len(trovati),
        totale=len(tutti),
        massimo=conversazioni.MASSIMO,
        filtri={"giorni": giorni, "esito": esito, "pollice": pollice, "testo": testo,
                "installazione": installazione, "strumento": strumento},
        esiti=conversazioni.ESITI,
        conservati=settings().log_giorni,
    )


@router.get("/statistiche", response_class=HTMLResponse)
async def statistiche_pagina(request: Request, giorni: int = 30, utente: str = Depends(amministratore)):
    """Quanto e' usato il chatbot e come risponde, dal registro."""
    conservati = settings().log_giorni
    periodi = sorted({g for g in (7, 30, 90) if g <= conservati} | {conservati})
    giorni = giorni if giorni in periodi else min(periodi, key=lambda g: abs(g - giorni))
    return pagina(request, "statistiche.html", utente=utente, giorni=giorni, periodi=periodi,
                  s=statistiche.calcola(_righe(request, giorni)))


@router.get("/conversazioni/{id}", response_class=HTMLResponse)
async def conversazioni_sessione(id: str, request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    turni = conversazioni.sessione(conversazioni.turni(_righe(request)), id)
    if not turni:
        raise HTTPException(status_code=404, detail="Nessuna sessione con questo codice nel registro.")
    return pagina(request, "sessione.html", utente=utente, id=id, turni=turni, passi=prova.PASSI,
                  giudizi=_valutazioni(request).ultime(), fatto=fatto,
                  punti=valutazione.PUNTI, valori=valutazione.GIUDIZI)


# ---------- la valutazione ----------

def _valutazioni(request: Request) -> valutazione.Valutazioni:
    registro = getattr(request.app.state, "registro", None)
    cartella = registro.cartella if registro else settings().log_path / nome_pack(_pack(request))
    return valutazione.Valutazioni(cartella)


FILTRI_VALUTAZIONE = ("esito", "pollice", "installazione", "strumento", "testo")


def _filtro_valutazione(campi: dict[str, str]) -> dict[str, Any]:
    try:
        giorni = int(campi.get("giorni") or 7)
    except ValueError:
        giorni = 7
    f: dict[str, Any] = {"giorni": max(0, min(giorni, settings().log_giorni))}
    for k in FILTRI_VALUTAZIONE:
        f[k] = (campi.get(k) or "").strip()
    if f["esito"] not in conversazioni.ESITI:
        f["esito"] = ""
    if f["pollice"] not in conversazioni.POLLICI:
        f["pollice"] = ""
    return f


@router.get("/valutazione", response_class=HTMLResponse)
async def valutazione_pagina(request: Request, utente: str = Depends(amministratore)):
    """Il modello giudica le conversazioni scelte; una persona conferma o corregge."""
    f = _filtro_valutazione(dict(request.query_params))
    giudizi = _valutazioni(request).ultime()
    tutti = conversazioni.turni(_righe(request))
    per_turno = {t["turno"]: t for t in tutti if t.get("turno")}
    nel_filtro = conversazioni.filtra(conversazioni.turni(_righe(request, f["giorni"])),
                                      f["esito"], f["pollice"], f["testo"], f["installazione"], f["strumento"])
    da_mandare = [t for t in nel_filtro if t.get("turno") not in giudizi and t.get("esito") != "errore"]
    ordine = {"male": 0, "da rivedere": 1, "bene": 2}
    elenco = []
    for turno, g in giudizi.items():
        t = per_turno.get(turno)
        if t is None:
            continue
        elenco.append({"g": g, "t": t, "insieme": valutazione.peggiore(g.get("punti") or {})})
    da_confermare = sorted((e for e in elenco if e["g"].get("chi") != valutazione.PERSONA),
                           key=lambda e: (ordine[e["insieme"]], e["t"].get("quando", "")))
    confermati = sorted((e for e in elenco if e["g"].get("chi") == valutazione.PERSONA),
                        key=lambda e: e["g"].get("quando", ""), reverse=True)
    config = settings()
    try:
        giudice = settings_wiki()             # giudica il modello della wiki
    except ProfiloMancante:
        giudice = config
    lavori = _lavori(request)
    return pagina(
        request, "valutazione.html", utente=utente, filtri=f, esiti=conversazioni.ESITI,
        conservati=config.log_giorni, nel_filtro=len(nel_filtro), da_mandare=len(da_mandare),
        modello_attivo=giudice.llm_model, profilo=giudice.modello,
        da_confermare=da_confermare, confermati=confermati[:100],
        ultimo=lavori.ultimo("valuta"), occupato=lavori.occupato,
    )


# ---------- le richieste degli interessati ----------

def _scelte(corpo: bytes) -> tuple[dict[str, str], set[str]]:
    tutti = parse_qs(corpo.decode(), keep_blank_values=True)
    return {k: v[0] for k, v in tutti.items()}, {s for s in tutti.get("sessioni", []) if s}


def _cartella_registro(request: Request) -> Path:
    return _valutazioni(request).cartella


DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@router.get("/interessati", response_class=HTMLResponse)
async def interessati_pagina(request: Request, testo: str = "", dal: str = "", al: str = "",
                             fatto: str = "", utente: str = Depends(amministratore)):
    """Trovare le conversazioni di una persona, per testo e date."""
    dal = dal if DATA.match(dal) else ""
    al = al if DATA.match(al) else ""
    cercato = bool(" ".join(testo.split()) or dal or al)
    trovate = interessati.cerca(_righe(request), testo, dal, al) if cercato else []
    return pagina(request, "interessati.html", utente=utente, filtri={"testo": testo, "dal": dal, "al": al},
                  cercato=cercato, trovate=trovate[: interessati.MASSIMO], quante=len(trovate),
                  massimo=interessati.MASSIMO, conservati=settings().log_giorni, fatto=fatto,
                  storico=interessati.storico(_cartella_registro(request))[:20])


@router.post("/interessati/esporta")
async def interessati_esporta(request: Request, utente: str = Depends(amministratore)):
    _, sessioni = _scelte(await request.body())
    if not sessioni:
        raise HTTPException(status_code=422, detail="Nessuna sessione scelta.")
    documento = interessati.esporta(_righe(request), _valutazioni(request), sessioni)
    log.info("cruscotto: %s ha esportato %d sessioni", utente, len(sessioni))
    nome = f"conversazioni-{datetime.now(timezone.utc):%Y%m%d-%H%M}.json"
    return JSONResponse(documento, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


@router.post("/interessati/conferma", response_class=HTMLResponse)
async def interessati_conferma(request: Request, utente: str = Depends(amministratore)):
    """Prima di cancellare: cosa sparisce, e il motivo."""
    _, sessioni = _scelte(await request.body())
    if not sessioni:
        raise HTTPException(status_code=422, detail="Nessuna sessione scelta.")
    scelte = [s for s in interessati.cerca(_righe(request)) if s["sessione"] in sessioni]
    return pagina(request, "interessati_conferma.html", utente=utente, scelte=scelte,
                  turni=sum(s["turni"] for s in scelte))


@router.post("/interessati/cancella")
async def interessati_cancella(request: Request, utente: str = Depends(amministratore)):
    campi, sessioni = _scelte(await request.body())
    if campi.get("conferma") != "si":
        raise HTTPException(status_code=422, detail="La cancellazione vuole la conferma.")
    try:
        conti = interessati.cancella(_cartella_registro(request), sessioni, campi.get("motivo", ""))
    except ValueError as exc:
        scelte = [s for s in interessati.cerca(_righe(request)) if s["sessione"] in sessioni]
        risposta = pagina(request, "interessati_conferma.html", utente=utente, scelte=scelte,
                          turni=sum(s["turni"] for s in scelte), errore=str(exc))
        risposta.status_code = 422
        return risposta
    log.info("cruscotto: %s ha cancellato %d sessioni (%d turni)", utente, conti["sessioni"], conti["turni"])
    return RedirectResponse(f"/admin/interessati?fatto={conti['sessioni']}-{conti['turni']}", status_code=303)


@router.get("/mancanti", response_class=HTMLResponse)
async def mancanti_pagina(request: Request, utente: str = Depends(amministratore)):
    """Cosa manca al sito: le domande senza risposta e quelle dove una
    persona ha confermato che mancava la conoscenza."""
    from ..wiki.lint import contenuti_mancanti

    gruppi = contenuti_mancanti(_righe(request), list(_valutazioni(request).ultime().values()),
                                request.app.state.wiki_config.parole_vuote)
    return pagina(request, "mancanti.html", utente=utente, domande=gruppi, conservati=settings().log_giorni)


@router.post("/valutazione/lancia")
async def valutazione_lancia(request: Request, utente: str = Depends(amministratore)):
    f = _filtro_valutazione(_campi(await request.body()))
    altri: list[str] = ["--giorni", str(f["giorni"])]
    for k in FILTRI_VALUTAZIONE:
        if f[k]:
            altri += [f"--{k}", f[k]]
    try:
        await _lavori(request).lancia("valuta", conoscenza.ambiente(_pack(request), settings().modello, settings().modello_wiki),
                                      tuple(altri))
    except conoscenza.Occupato as exc:
        raise HTTPException(status_code=409, detail=f"Sta già girando «{exc}»: aspetta che finisca, o fermalo.")
    log.info("cruscotto: %s ha lanciato la valutazione delle conversazioni", utente)
    return RedirectResponse("/admin/conoscenza#in-corso", status_code=303)


@router.post("/valutazione/turno")
async def valutazione_turno(request: Request, utente: str = Depends(amministratore)):
    """Una persona conferma o corregge il giudizio su un turno."""
    campi = _campi(await request.body())
    turno, sessione = campi.get("turno", ""), campi.get("sessione", "")
    if not turno or not any(t.get("turno") == turno for t in conversazioni.turni(_righe(request))):
        raise HTTPException(status_code=404, detail="Questo turno non c'è nel registro.")
    punti = {p: campi.get(p, "") for p in valutazione.PUNTI}
    if any(v not in valutazione.GIUDIZI for v in punti.values()):
        raise HTTPException(status_code=422, detail="Ogni punto è bene, da rivedere o male.")
    valutazioni = _valutazioni(request)
    prima = valutazioni.ultime().get(turno, {})
    valutazioni.scrivi({
        "turno": turno, "sessione": sessione, "chi": valutazione.PERSONA, "punti": punti,
        "motivi": prima.get("motivi", {}), "manca": campi.get("manca") == "si",
        "motivo_conoscenza": prima.get("motivo_conoscenza", ""),
        "nota": " ".join(campi.get("nota", "").split())[:500],
        "prima": prima.get("chi", ""),
    })
    log.info("cruscotto: %s ha giudicato un turno", utente)
    if campi.get("ritorno") == "valutazione":
        return RedirectResponse("/admin/valutazione#da-confermare", status_code=303)
    return RedirectResponse(f"/admin/conversazioni/{sessione}?fatto={turno}#{turno}", status_code=303)


# ---------- il modello ----------

def _campi(corpo: bytes) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(corpo.decode(), keep_blank_values=True).items()}


def _pagina_modello(request: Request, utente: str, **dati) -> HTMLResponse:
    return pagina(
        request,
        "modello.html",
        utente=utente,
        profili=modello.elenco(),
        chiavi=modello.chiavi_note(),
        token_predefiniti=modello.token_predefiniti(),
        compiti={
            "scelta": "quando sceglie lo strumento",
            "risposta": "quando scrive la risposta",
            "wiki": "quando distilla la wiki",
        },
        **dati,
    )


@router.get("/modello", response_class=HTMLResponse)
async def modello_pagina(request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    return _pagina_modello(request, utente, fatto=fatto)


@router.post("/modello/attiva")
async def modello_attiva(request: Request, utente: str = Depends(amministratore)):
    nome = _campi(await request.body()).get("profilo", "")
    try:
        modello.attiva(request.app.state, nome)
    except modello.NonFatto as exc:
        return _pagina_modello(request, utente, errore=str(exc))
    log.info("cruscotto: %s ha attivato il profilo %s", utente, nome)
    return RedirectResponse(f"/admin/modello?fatto=attivo#{nome}", status_code=303)


@router.post("/modello/wiki")
async def modello_wiki(request: Request, utente: str = Depends(amministratore)):
    """Il profilo per la wiki e la valutazione; vuoto, lo stesso del chatbot."""
    nome = _campi(await request.body()).get("profilo", "")
    try:
        modello.attiva_wiki(nome)
    except modello.NonFatto as exc:
        return _pagina_modello(request, utente, errore=str(exc))
    log.info("cruscotto: %s ha scelto per la wiki il profilo %s", utente, nome or "del chatbot")
    return RedirectResponse(f"/admin/modello?fatto=wiki#{nome}", status_code=303)


@router.post("/modello/ragionamento")
async def modello_ragionamento(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    nome = campi.get("profilo", "")
    try:
        modello.ragionamento(
            request.app.state, nome, {c: campi.get(c) == "si" for c in ("scelta", "risposta", "wiki")}
        )
    except modello.NonFatto as exc:
        return _pagina_modello(request, utente, errore=str(exc), errore_profilo=nome)
    log.info("cruscotto: %s ha cambiato il ragionamento del profilo %s", utente, nome)
    return RedirectResponse(f"/admin/modello?fatto=ragionamento#{nome}", status_code=303)


@router.post("/modello/nuovo")
async def modello_nuovo(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        modello.nuovo(
            campi.get("nome", ""), campi.get("base_url", ""), campi.get("modello", ""),
            chiave=campi.get("chiave", ""), riusa=campi.get("riusa", ""),
            fornitore=campi.get("fornitore", ""), paese=campi.get("paese", ""),
            max_tokens=campi.get("max_tokens", ""),
        )
    except modello.NonFatto as exc:
        # La chiave non torna nella pagina: la si riscrive.
        bozza = {k: campi.get(k, "") for k in ("nome", "base_url", "modello", "riusa", "fornitore", "paese", "max_tokens")}
        return _pagina_modello(request, utente, errore=str(exc), bozza=bozza)
    nome = campi.get("nome", "").strip()
    log.info("cruscotto: %s ha aggiunto il profilo %s", utente, nome)
    return RedirectResponse(f"/admin/modello?fatto=nuovo#{nome}", status_code=303)


@router.post("/modello/dove")
async def modello_dove(request: Request, utente: str = Depends(amministratore)):
    """Chi fa girare il modello di un profilo, e dove: lo legge chi usa il chatbot."""
    campi = _campi(await request.body())
    nome = campi.get("profilo", "")
    try:
        modello.dove(nome, campi.get("fornitore", ""), campi.get("paese", ""))
    except modello.NonFatto as exc:
        return _pagina_modello(request, utente, errore=str(exc), errore_profilo=nome)
    log.info("cruscotto: %s ha scritto dove gira il profilo %s", utente, nome)
    return RedirectResponse(f"/admin/modello?fatto=dove#{nome}", status_code=303)


@router.post("/modello/token")
async def modello_token(request: Request, utente: str = Depends(amministratore)):
    """Il limite di token di un profilo; vuoto, quello del .env."""
    campi = _campi(await request.body())
    nome = campi.get("profilo", "")
    try:
        modello.limite_token(request.app.state, nome, campi.get("max_tokens", ""))
    except modello.NonFatto as exc:
        return _pagina_modello(request, utente, errore=str(exc), errore_profilo=nome)
    log.info("cruscotto: %s ha cambiato il limite di token del profilo %s", utente, nome)
    return RedirectResponse(f"/admin/modello?fatto=token#{nome}", status_code=303)


@router.post("/modello/prova")
async def modello_prova(request: Request, utente: str = Depends(amministratore)):
    try:
        nome = str((await request.json()).get("profilo", ""))
    except ValueError:
        nome = ""
    if not any(p.nome == nome for p in modello.elenco()):
        raise HTTPException(status_code=404, detail="Nessun profilo con questo nome.")
    log.info("cruscotto: %s prova il collegamento del profilo %s", utente, nome)
    return JSONResponse(await modello.prova(nome))


# ---------- la base di conoscenza ----------

def _lavori(request: Request) -> conoscenza.Lavori:
    stato = request.app.state
    lavori = getattr(stato, "lavori", None)
    if lavori is None:
        from ..api.routes import ricarica_wiki

        pack = _pack(request)

        def dopo(lavoro: conoscenza.Lavoro) -> None:
            if lavoro.cambia_la_wiki:
                indice = ricarica_wiki(stato)
                log.info("cruscotto: wiki riletta dopo «%s»: %d pagine", lavoro.titolo, len(indice.pagine))

        lavori = conoscenza.Lavori(settings().log_path / nome_pack(pack) / "lavori", dopo)
        stato.lavori = lavori
    return lavori


@router.get("/conoscenza", response_class=HTMLResponse)
async def conoscenza_pagina(request: Request, utente: str = Depends(amministratore)):
    lavori = _lavori(request)
    return pagina(
        request,
        "conoscenza.html",
        utente=utente,
        riepilogo=conoscenza.riepilogo(_pack(request), request.app.state),
        lavori=[(l, lavori.ultimo(l.id)) for l in conoscenza.LAVORI.values()],
        da_zero=_da_zero(request, lavori),
        corrente=lavori.giro.lavoro.id if lavori.occupato else "",
        corrente_titolo=lavori.giro.lavoro.titolo if lavori.occupato else "",
    )


def _voci_della_mappa(request: Request) -> int:
    from ..wiki.mapping import leggi_mappa

    wiki = request.app.state.wiki_config
    return len(leggi_mappa(wiki, set(wiki.types)))


def _da_zero(request: Request, lavori: conoscenza.Lavori) -> list[dict]:
    """I passi di una wiki da zero, in fila, e quali sono fatti."""
    revisionata = lavori.revisionata()
    passi = []
    for id in conoscenza.DA_ZERO:
        l = conoscenza.lavoro(id)
        if l is None:
            continue
        if id == "zero-mappa":
            fatto = bool(lavori.riuscito(id)) or _voci_della_mappa(request) > 0
        elif id == "zero-revisione":
            fatto = revisionata
        else:
            fatto = bool(lavori.riuscito(id))
        passi.append({"l": l, "ultimo": lavori.ultimo(id), "fatto": fatto,
                      "bloccato": l.dopo_la_revisione and not revisionata})
    return passi


@router.get("/conoscenza/mappa", response_class=HTMLResponse)
async def conoscenza_mappa(request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    """La mappa della wiki, da correggere prima di distillare, con accanto
    cio' che la revisione ha segnalato."""
    return _pagina_mappa(request, utente, fatto=fatto)


def _pagina_mappa(request: Request, utente: str, **dati) -> HTMLResponse:
    file = request.app.state.wiki_config.map_file
    lavori = _lavori(request)
    testo = dati.pop("scritto", None)
    if testo is None:
        testo = file.read_text(encoding="utf-8") if file.is_file() else ""
    return pagina(request, "mappa.html", utente=utente, testo=testo,
                  file=file.relative_to(_pack(request)) if file.is_relative_to(_pack(request)) else file,
                  revisione=lavori.ultimo("zero-revisione"), revisionata=lavori.revisionata(),
                  occupato=lavori.occupato, **dati)


@router.post("/conoscenza/mappa")
async def conoscenza_mappa_salva(request: Request, utente: str = Depends(amministratore)):
    from ..wiki.mapping import parse_voci

    lavori = _lavori(request)
    if lavori.occupato:
        return _pagina_mappa(request, utente, problemi=["sta girando un lavoro: la mappa si salva quando è finito"],
                             scritto=_campi(await request.body()).get("testo", ""))
    testo = prompt._normalizza(_campi(await request.body()).get("testo", "")).rstrip("\n") + "\n"
    wiki = request.app.state.wiki_config
    voci, scarti = parse_voci(testo, set(wiki.types))
    problemi = [f"riga che non è una voce: {r}" for r in scarti]
    if not voci:
        problemi.insert(0, "la mappa non ha nessuna voce: ogni voce è una riga «- slug | tipo | nome | descrizione»")
    if problemi:
        return _pagina_mappa(request, utente, problemi=problemi, scritto=testo)
    prompt._scrivi(wiki.map_file, testo)
    lavori.mappa_salvata()
    log.info("cruscotto: %s ha salvato la mappa (%d voci)", utente, len(voci))
    return RedirectResponse("/admin/conoscenza/mappa?fatto=salvata", status_code=303)


@router.get("/conoscenza/redazione", response_class=HTMLResponse)
async def conoscenza_redazione(request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    """I testi che i prompt della distillazione leggono: come si scrive la wiki."""
    return pagina(request, "redazione.html", utente=utente, fatto=fatto, **redazione.leggi(_pack(request)))


@router.post("/conoscenza/redazione")
async def conoscenza_redazione_salva(request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        redazione.salva(_pack(request), campi)
    except il_pack.NonSalvato as exc:
        dati = redazione.leggi(_pack(request))
        return pagina(request, "redazione.html", utente=utente, problemi=exc.problemi, **dati)
    prompt.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato i testi di redazione della wiki", utente)
    return RedirectResponse("/admin/conoscenza/redazione?fatto=salvato", status_code=303)


@router.get("/conoscenza/grafo.json")
async def conoscenza_grafo_dati(request: Request, utente: str = Depends(amministratore)):
    return JSONResponse(grafo.dati(request.app.state.indice, request.app.state.wiki_config))


@router.get("/conoscenza/grafo", response_class=HTMLResponse)
async def conoscenza_grafo(request: Request, centro: str = "", utente: str = Depends(amministratore)):
    """La wiki come un grafo: un punto per pagina, una linea per rimando."""
    return pagina(request, "grafo.html", utente=utente, centro=centro)


@router.get("/conoscenza/pagina/{slug}", response_class=HTMLResponse)
async def conoscenza_pagina(slug: str, request: Request, utente: str = Depends(amministratore)):
    indice = request.app.state.indice
    p = indice.pagina(slug)
    if p is None:
        raise HTTPException(status_code=404, detail="Questa pagina non c'è nella wiki.")
    esiste = {s: q.nome for s, q in indice.pagine.items()}
    wiki = request.app.state.wiki_config
    return pagina(
        request, "pagina_wiki.html", utente=utente, p=p,
        famiglia=wiki.family_name_of(p.tipo) or "",
        sezioni=[(s.titolo, grafo.in_html(s.corpo, esiste)) for s in p.sezioni if not s.vuota],
        citata_da=grafo.chi_cita(indice, slug),
    )


@router.post("/conoscenza/lavoro/{id}")
async def conoscenza_lancia(id: str, request: Request, utente: str = Depends(amministratore)):
    if id in conoscenza.DALLA_SUA_PAGINA:
        raise HTTPException(status_code=404, detail="Questo lavoro parte dalla sua pagina.")
    try:
        await _lavori(request).lancia(id, conoscenza.ambiente(_pack(request), settings().modello, settings().modello_wiki))
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un lavoro con questo nome.")
    except conoscenza.Occupato as exc:
        raise HTTPException(status_code=409, detail=f"Sta già girando «{exc}»: aspetta che finisca, o fermalo.")
    except conoscenza.NonAncora as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    log.info("cruscotto: %s ha lanciato «%s»", utente, conoscenza.lavoro(id).titolo)
    return JSONResponse({"lavoro": id})


@router.get("/conoscenza/flusso")
async def conoscenza_flusso(request: Request, utente: str = Depends(amministratore)):
    lavori = _lavori(request)

    async def flusso():
        async for evento in lavori.segui():
            yield events.encode(evento)

    return StreamingResponse(
        flusso(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/conoscenza/ferma")
async def conoscenza_ferma(request: Request, utente: str = Depends(amministratore)):
    fermato = _lavori(request).ferma()
    if fermato:
        log.info("cruscotto: %s ha fermato un lavoro", utente)
    return JSONResponse({"fermato": fermato})


# ---------- gli strumenti ----------

def _pagina_strumenti(request: Request, utente: str, **dati) -> HTMLResponse:
    return pagina(
        request, "strumenti.html", utente=utente,
        servers=strumenti.elenco(_pack(request), getattr(request.app.state, "mcp", None)),
        trasporti=strumenti.TRASPORTI_DA_QUI, posta=strumenti.posta_attuale(),
        tipi_campo=campi_azione.TIPI, minimi=[c.etichetta for c in (*campi_azione.MINIMI, campi_azione.CONSENSO)],
        quando_email=strumenti.QUANDO_EMAIL, **dati,
    )


def _intestazioni_dal_modulo(corpo: bytes) -> tuple[dict[str, str], list[tuple[str, str]]]:
    tutti = parse_qs(corpo.decode(), keep_blank_values=True)
    campi = {k: v[0] for k, v in tutti.items()}
    nomi, valori = tutti.get("intestazione_nome", []), tutti.get("intestazione_valore", [])
    return campi, list(zip(nomi, valori))


async def _dopo_un_cambio(request: Request, utente: str, cosa: str, ancora: str):
    await strumenti.ricarica(request.app.state, _pack(request))
    log.info("cruscotto: %s ha cambiato %s; registro degli strumenti ricaricato", utente, cosa)
    return RedirectResponse(f"/admin/strumenti?fatto=1#{ancora}", status_code=303)


@router.get("/strumenti", response_class=HTMLResponse)
async def strumenti_pagina(request: Request, fatto: str = "", utente: str = Depends(amministratore)):
    return _pagina_strumenti(request, utente, fatto=fatto)


@router.post("/strumenti/server")
async def strumenti_server(request: Request, utente: str = Depends(amministratore)):
    campi, intestazioni = _intestazioni_dal_modulo(await request.body())
    try:
        strumenti.salva_server(
            _pack(request), originale=campi.get("originale", ""), nome=campi.get("nome", ""),
            trasporto=campi.get("trasporto", ""), url=campi.get("url", ""),
            descrizione=campi.get("descrizione", ""), chi_risponde=campi.get("chi_risponde", ""),
            intestazioni=intestazioni,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un server con questo nome.")
    except (strumenti.NonFatto, strumenti.NonSalvato) as exc:
        problemi = exc.problemi if isinstance(exc, strumenti.NonSalvato) else [str(exc)]
        # I valori delle intestazioni non tornano nella pagina: sono segreti.
        bozza = {k: campi.get(k, "") for k in ("originale", "nome", "trasporto", "url", "descrizione", "chi_risponde")}
        return _pagina_strumenti(request, utente, problemi=problemi, bozza=bozza)
    nome = campi.get("nome", "").strip()
    return await _dopo_un_cambio(request, utente, f"il server {nome}", f"server-{nome}")


@router.post("/strumenti/server/{nome}/acceso")
async def strumenti_acceso(nome: str, request: Request, utente: str = Depends(amministratore)):
    acceso = _campi(await request.body()).get("acceso") == "si"
    try:
        strumenti.accendi(_pack(request), nome, acceso)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un server con questo nome.")
    except strumenti.NonSalvato as exc:
        return _pagina_strumenti(request, utente, problemi=exc.problemi)
    return await _dopo_un_cambio(request, utente, f"l'accensione di {nome}", f"server-{nome}")


@router.post("/strumenti/scheda/{server}/{tool}")
async def strumenti_scheda(server: str, tool: str, request: Request, utente: str = Depends(amministratore)):
    campi = _campi(await request.body())
    try:
        strumenti.salva_scheda(_pack(request), server, tool, campi)
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è uno strumento con questo nome.")
    except strumenti.NonSalvato as exc:
        return _pagina_strumenti(request, utente, problemi=exc.problemi, errore_scheda=f"{server}__{tool}")
    return await _dopo_un_cambio(request, utente, f"la scheda di {server}__{tool}", f"scheda-{server}__{tool}")


@router.post("/strumenti/prova")
async def strumenti_prova(request: Request, utente: str = Depends(amministratore)):
    campi, intestazioni = _intestazioni_dal_modulo(await request.body())
    esito = await strumenti.prova(
        campi.get("trasporto", ""), campi.get("url", ""), intestazioni,
        pack=_pack(request), originale=campi.get("originale", ""),
    )
    return JSONResponse(esito)


@router.post("/strumenti/email")
async def strumenti_email(request: Request, utente: str = Depends(amministratore)):
    tutti = parse_qs((await request.body()).decode(), keep_blank_values=True)
    campi = {k: v[0] for k, v in tutti.items()}
    nome = campi.get("nome", "").strip()
    try:
        strumenti.salva_email(
            _pack(request), originale=campi.get("originale", ""), nome=nome,
            destinatario=campi.get("destinatario", ""), prefisso=campi.get("oggetto_prefisso", ""),
            informativa=campi.get("informativa", ""), campi=strumenti.campi_dal_modulo(tutti),
            quando=campi.get("quando", ""),
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Non c'è un'email con questo nome.")
    except (strumenti.NonFatto, strumenti.NonSalvato) as exc:
        problemi = exc.problemi if isinstance(exc, strumenti.NonSalvato) else [str(exc)]
        return _pagina_strumenti(request, utente, problemi=problemi)
    return await _dopo_un_cambio(request, utente, f"l'email {nome}", f"server-{nome}")


@router.post("/strumenti/posta")
async def strumenti_posta(request: Request, utente: str = Depends(amministratore)):
    try:
        strumenti.salva_posta(_campi(await request.body()))
    except strumenti.NonFatto as exc:
        return _pagina_strumenti(request, utente, problemi=[str(exc)])
    log.info("cruscotto: %s ha cambiato la posta", utente)
    return RedirectResponse("/admin/strumenti?fatto=1#posta", status_code=303)


@router.post("/strumenti/email/{nome}/prova")
async def strumenti_email_prova(nome: str, request: Request, utente: str = Depends(amministratore)):
    log.info("cruscotto: %s prova l'invio di %s", utente, nome)
    return JSONResponse(await strumenti.prova_invio(request.app.state, nome))
