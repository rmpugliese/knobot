"""La prima configurazione di un'installazione, dal browser.

Sul server il contenitore parte con una cartella dati vuota: niente `.env`,
niente pack, niente installazioni. Invece di preparare i file a mano, chi
installa apre il cruscotto e compila una pagina: l'accesso al cruscotto, il
modello con la sua chiave, l'archivio del pack e l'indirizzo del sito. Il
motore salva tutto dove serve e riparte.

**Chi puo' farla.** Un servizio appena acceso e raggiungibile da fuori,
senza password, sarebbe di chi arriva prima. All'avvio il motore scrive nel
suo log un codice d'accesso, che la pagina chiede: il log lo legge solo chi
ha accesso al server. Il codice sta solo in memoria e cambia a ogni avvio.

**Tutto o niente.** Si controlla ogni campo, si prova il modello e si
controlla il pack prima di scrivere qualsiasi cosa: un passo sbagliato fa
ripetere la pagina e non lascia una configurazione a meta'.

Esiste solo con una cartella dati (`KNOBOT_DATI`), finche' mancano le
credenziali del cruscotto. In sviluppo il cruscotto non configurato dice,
come prima, quale comando lanciare.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import signal
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..archivio import ArchivioNonValido, scompatta
from ..config import Settings, cartella_dati, env_file, profili
from ..installations import InstallationRegistry, InstallazioneNonValida, controlla_origine
from . import modello
from .sicurezza import Tentativi, hash_password

log = logging.getLogger("knobot")

PAGINA = "/admin/prima-configurazione"
router = APIRouter()

PASSWORD_MINIMA = 12
# Le pagine che restano raggiungibili mentre si configura.
APERTE = (PAGINA, "/admin/static/")


def serve(config: Settings) -> bool:
    """Se questo avvio e' una prima configurazione: c'e' una cartella dati,
    e mancano le credenziali del cruscotto."""
    return cartella_dati() is not None and not (
        config.admin_utente and config.admin_password_hash and config.admin_segreto
    )


def _riavvia() -> None:
    """Il processo esce, e Docker lo fa ripartire (`restart:
    unless-stopped`): cosi' carica il pack e la configurazione nuova come a
    ogni avvio, senza un secondo modo di caricarli."""
    asyncio.get_running_loop().call_later(1.5, os.kill, os.getpid(), signal.SIGTERM)


def avvia(app: FastAPI) -> None:
    """L'avvio senza configurazione: niente pack da caricare, un codice
    d'accesso nel log, e solo la pagina della prima configurazione aperta."""
    codice = "-".join(secrets.token_hex(2) for _ in range(3))
    app.state.in_configurazione = True
    app.state.codice_configurazione = codice
    app.state.configurazione_fatta = False
    app.state.tentativi_configurazione = Tentativi()
    app.state.riavvia = getattr(app.state, "riavvia", None) or _riavvia
    log.warning("PRIMA CONFIGURAZIONE: apri %s dal browser. Codice d'accesso: %s", PAGINA, codice)


def monta(app: FastAPI) -> None:
    app.include_router(router)

    @app.middleware("http")
    async def solo_la_prima_configurazione(request: Request, chiama_dopo):
        """Mentre si configura, il resto del servizio non c'e': il cruscotto
        porta alla prima configurazione, e chat, salute e widget rispondono
        che il servizio non e' ancora configurato."""
        if not getattr(request.app.state, "in_configurazione", False):
            return await chiama_dopo(request)
        percorso = request.url.path
        if percorso.startswith(APERTE):
            return await chiama_dopo(request)
        if percorso.startswith("/admin"):
            return RedirectResponse(PAGINA, status_code=303)
        return JSONResponse(
            {"status": "da configurare",
             "messaggio": "Il servizio non è ancora configurato: si configura dal cruscotto."},
            status_code=503,
        )


def _templates():
    from .pagine import templates

    return templates


def _mostra(request: Request, **dati: Any) -> HTMLResponse:
    """La pagina, senza il contesto comune del cruscotto: qui non c'e'
    ancora un pack da nominare."""
    profili_motore = profili(Settings().modelli_file)
    return _templates().TemplateResponse(request, "prima_configurazione.html", {
        "chatbot": "knobot",
        "pack": "",
        "profili": [
            {"nome": n, "fornitore": p.get("fornitore", ""), "paese": p.get("paese", ""),
             "chiave": p.get("chiave", "")}
            for n, p in profili_motore.items()
        ],
        "valori": {},
        "errore": "",
        **dati,
    })


@router.get(PAGINA, response_class=HTMLResponse)
async def pagina(request: Request):
    if not getattr(request.app.state, "in_configurazione", False):
        raise HTTPException(status_code=404)
    if request.app.state.configurazione_fatta:
        return _mostra(request, riparte=True)
    return _mostra(request)


class Sbagliato(ValueError):
    """Un campo da correggere: la pagina lo dice e non salva niente."""


def _origine(valore: str) -> str:
    valore = valore.strip().rstrip("/")
    if not valore.startswith("https://"):
        raise Sbagliato("L'indirizzo del sito deve cominciare con https://, per esempio https://www.miosito.it.")
    try:
        return controlla_origine(valore)
    except InstallazioneNonValida as exc:
        raise Sbagliato(str(exc)) from exc


@router.post(PAGINA, response_class=HTMLResponse)
async def salva(request: Request):
    stato = request.app.state
    if not getattr(stato, "in_configurazione", False) or stato.configurazione_fatta:
        raise HTTPException(status_code=404)
    modulo = await request.form()
    testo = {k: str(v).strip() for k, v in modulo.items() if isinstance(v, str)}
    # Cio' che si riscrive se c'e' da correggere: mai password, chiave o codice.
    valori = {k: testo.get(k, "") for k in ("utente", "profilo", "origine")}

    tentativi: Tentativi = stato.tentativi_configurazione
    attesa = tentativi.attesa()
    if attesa:
        return _mostra(request, valori=valori,
                       errore=f"Troppi codici sbagliati: riprova fra {attesa} secondi.")
    if not secrets.compare_digest(testo.get("codice", ""), stato.codice_configurazione):
        tentativi.sbagliato()
        log.warning("prima configurazione: codice d'accesso sbagliato")
        return _mostra(request, valori=valori,
                       errore="Il codice d'accesso non è quello del log del servizio.")
    tentativi.riuscito()

    archivio = modulo.get("pack")
    try:
        fatto = await _configura(request, testo, archivio)
    except Sbagliato as exc:
        return _mostra(request, valori=valori, errore=str(exc))
    stato.configurazione_fatta = True
    log.info("prima configurazione fatta: il servizio riparte")
    stato.riavvia()
    return _mostra(request, fatto=fatto)


async def _configura(request: Request, testo: dict[str, str], archivio: Any) -> dict[str, Any]:
    """Controlla tutto, poi scrive tutto. Restituisce cio' che la pagina
    finale mostra: lo script per il sito e cosa resta da fare."""
    dati = cartella_dati()
    assert dati is not None  # la pagina esiste solo con una cartella dati

    # 1. Il cruscotto.
    utente = testo.get("utente", "")
    password = testo.get("password", "")
    if not utente:
        raise Sbagliato("Serve un nome per entrare nel cruscotto.")
    if len(password) < PASSWORD_MINIMA:
        raise Sbagliato(f"La password deve avere almeno {PASSWORD_MINIMA} caratteri.")
    if password != testo.get("conferma", ""):
        raise Sbagliato("Le due password non coincidono.")

    # 2. Il modello.
    nome = testo.get("profilo", "")
    config = Settings()
    tutti = profili(config.modelli_file)
    if nome not in tutti:
        raise Sbagliato("Scegli il profilo del modello.")
    variabile = str(tutti[nome].get("chiave", "") or "")
    chiave = testo.get("chiave", "")
    if variabile and not chiave:
        raise Sbagliato(f"Il profilo {nome} vuole la sua chiave ({variabile}).")

    # 3. Il sito e il pack, solo controllati.
    origine = _origine(testo.get("origine", ""))
    if archivio is None or isinstance(archivio, str) or not getattr(archivio, "filename", ""):
        raise Sbagliato("Carica l'archivio .zip del pack.")

    # 4. Il modello risponde? Con la chiave data, senza scriverla ancora.
    prima = os.environ.get(variabile) if variabile else None
    if variabile:
        os.environ[variabile] = chiave
    try:
        prova = await modello.prova(nome)
    finally:
        if variabile:
            if prima is None:
                os.environ.pop(variabile, None)
            else:
                os.environ[variabile] = prima
    if not prova.get("ok"):
        raise Sbagliato(f"Il modello {nome} non risponde: {prova.get('errore', 'errore sconosciuto')}. "
                        "Controlla la chiave, o scegli un altro profilo.")

    # 5. Il pack: si scompatta e si controlla prima di prendere il posto.
    fd, provvisorio = tempfile.mkstemp(dir=dati, prefix=".pack-caricato.", suffix=".zip")
    try:
        with os.fdopen(fd, "wb") as f:
            while pezzo := await archivio.read(1024 * 1024):
                f.write(pezzo)
        scompatta(Path(provvisorio), dati / "pack")
    except ArchivioNonValido as exc:
        raise Sbagliato(f"Il pack non si installa: {exc}") from exc
    finally:
        Path(provvisorio).unlink(missing_ok=True)

    # 6. Da qui si scrive: tutto quello che poteva sbagliare e' passato.
    env = env_file()
    env.parent.mkdir(parents=True, exist_ok=True)
    pubblico = str(request.base_url).rstrip("/")
    for variabile_env, valore in (
        ("ADMIN_UTENTE", utente),
        ("ADMIN_PASSWORD_HASH", hash_password(password)),
        ("ADMIN_SEGRETO", secrets.token_urlsafe(32)),
        ("MODELLO", nome),
        *(((variabile, chiave),) if variabile else ()),
        ("BACKEND_URL_PUBBLICO", pubblico),
    ):
        modello.scrivi_variabile(env, variabile_env, valore)
    registro = InstallationRegistry(config.installations_path)
    registro.load()
    nome_sito = re.sub(r"^https://(www\.)?", "", origine)
    try:
        installazione = registro.crea(nome_sito, [origine], 20)
    except InstallazioneNonValida:
        installazione = next(i for i in registro.tutte if i.name == nome_sito)

    # Il controllo dell'installazione com'e' adesso; il modello e' gia' stato
    # provato qui sopra.
    from ..installazione import voci

    return {
        "controllo": voci(modello=False),
        "snippet": (f'<script src="{pubblico}/widget/knobot.js" data-api-url="{pubblico}"\n'
                    f'        data-token="{installazione.token}" defer></script>'),
        "origine": origine,
        "profilo": nome,
        "pack": (dati / "pack").name,
    }
