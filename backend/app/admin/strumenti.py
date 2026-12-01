"""Gli strumenti dal cruscotto: i server MCP del pack e le loro schede.

Si scrive `mcp_servers.json`, come si farebbe a mano, e poi il registro si
ricarica senza riavviare. Un salvataggio passa dal controllo del pack: se il
file nuovo porta un problema che prima non c'era, torna com'era.

I segreti (un token in un'intestazione) vanno nel `.env`, come le chiavi del
modello: il file riceve `${NOME}`, e nessuna pagina li rilegge.

Dal cruscotto si aggiungono server raggiungibili in rete (`sse`,
`streamable_http`). Un server `stdio` e' un comando da eseguire sul server
del chatbot: si dichiara nel file, a mano, e qui se ne cambiano solo le
schede e l'accensione. Una password del cruscotto rubata non deve diventare
un comando eseguito.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..archivio import nome_pack
from ..mcpclient.registry import Registro, Server, _senza_segreti
from ..pack import forma
from . import modello
from .prompt import NonSalvato, _json, _scrivi

TRASPORTI_DA_QUI = ("sse", "streamable_http")
NOME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
CHIAVI_SCHEDA = ("etichetta", "quando", "dopo_il_risultato", "negato")
SEPARATORE_QUANDO = "\n\n"


class NonFatto(ValueError):
    pass


@dataclass
class Strumento:
    nome: str
    etichetta: str = ""
    quando: str = ""
    dopo: str = ""
    negato: str = ""
    dichiarato: bool = True      # ha una scheda nel file
    offerto: bool = False        # il server lo elenca davvero


@dataclass
class VoceServer:
    nome: str
    tipo: str                    # "email" per l'azione, se no il trasporto
    acceso: bool
    url: str = ""
    comando: str = ""
    descrizione: str = ""
    chi_risponde: str = ""
    intestazioni: dict[str, str] = field(default_factory=dict)   # nome -> ${VAR} o testo
    raggiungibile: bool | None = None
    errore: str = ""
    strumenti: list[Strumento] = field(default_factory=list)
    destinatario: str = ""
    prefisso: str = ""
    informativa: str = ""
    campi: list[dict[str, Any]] = field(default_factory=list)

    @property
    def da_qui(self) -> bool:
        return self.tipo in TRASPORTI_DA_QUI


def _file(pack: Path) -> Path:
    return pack / "mcp_servers.json"


def _leggi(pack: Path) -> dict[str, Any]:
    f = _file(pack)
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"servers": []}


def elenco(pack: Path, mcp: Registro | None) -> list[VoceServer]:
    salute = {s["nome"]: s for s in (mcp.salute()["server"] if mcp else [])}
    fuori = []
    for voce in _leggi(pack).get("servers", []):
        nome = voce.get("name", "?")
        stato = salute.get(nome)
        offerti = {q.split("__", 1)[1] for q in (stato or {}).get("strumenti", [])}
        negati = {q.split("__", 1)[1] for q in (mcp.negati if mcp else {}) if q.startswith(f"{nome}__")}
        schede = voce.get("tools") or {}
        strumenti = [
            Strumento(
                nome=t,
                etichetta=str(s.get("etichetta", "")),
                quando=SEPARATORE_QUANDO.join(s.get("quando") or ()),
                dopo=str(s.get("dopo_il_risultato", "")),
                negato=str(s.get("negato", "")),
                offerto=t in offerti or t in negati,
            )
            for t, s in schede.items()
        ]
        # Gli strumenti che il server offre e il pack non ha ancora descritto.
        strumenti += [Strumento(nome=t, dichiarato=False, offerto=True)
                      for t in sorted(offerti - set(schede))]
        fuori.append(VoceServer(
            nome=nome,
            tipo=voce.get("tipo") or voce.get("transport", "sse"),
            acceso=voce.get("enabled", True),
            url=str(voce.get("url", "")),
            comando=" ".join([str(voce.get("command", ""))] + [str(a) for a in voce.get("args", [])]).strip(),
            descrizione=str(voce.get("description", "")),
            chi_risponde=str(voce.get("chi_risponde", "")),
            intestazioni={k: str(v) for k, v in (voce.get("headers") or {}).items()},
            raggiungibile=stato.get("raggiungibile") if stato else None,
            errore=str((stato or {}).get("errore") or ""),
            strumenti=strumenti,
            destinatario=str(voce.get("destinatario", "")),
            prefisso=str(voce.get("oggetto_prefisso", "")),
            informativa=str(voce.get("informativa", "")),
            campi=list(voce.get("campi") or []),
        ))
    return fuori


# ---------- scrivere ----------

def _salva(pack: Path, dati: dict[str, Any]) -> None:
    """Riscrive il file; se il pack non passa piu' il controllo, torna com'era."""
    f = _file(pack)
    vecchio = f.read_text(encoding="utf-8") if f.is_file() else None
    prima = set(forma(pack))
    _scrivi(f, _json(dati))
    nuovi = [p for p in forma(pack) if p not in prima]
    if nuovi:
        if vecchio is None:
            f.unlink(missing_ok=True)
        else:
            _scrivi(f, vecchio)
        raise NonSalvato(nuovi)


def _voce(dati: dict[str, Any], nome: str) -> dict[str, Any]:
    for v in dati.get("servers", []):
        if v.get("name") == nome:
            return v
    raise KeyError(nome)


def variabile_per(server: str, intestazione: str) -> str:
    """`clinicaltrials` + `Authorization` → `CLINICALTRIALS_AUTHORIZATION`."""
    return re.sub(r"[^A-Z0-9]+", "_", f"{server}_{intestazione}".upper()).strip("_")


def _intestazioni(server: str, nuove: list[tuple[str, str]], vecchie: dict[str, str],
                  env: Path | None) -> dict[str, str]:
    """Le intestazioni da scrivere nel file. Un valore vuoto tiene quello di
    prima; uno con `${` si scrive com'e'; un valore in chiaro e' un segreto,
    e va nel .env."""
    fuori: dict[str, str] = {}
    for nome, valore in nuove:
        nome, valore = nome.strip(), valore.strip()
        if not nome:
            continue
        if not re.fullmatch(r"[A-Za-z0-9-]{1,60}", nome):
            raise NonFatto(f"«{nome}» non è il nome di un'intestazione.")
        if not valore:
            if nome in vecchie:
                fuori[nome] = vecchie[nome]
            continue
        if "${" in valore:
            fuori[nome] = valore
            continue
        variabile = variabile_per(server, nome)
        try:
            modello.scrivi_variabile(env or modello.ENV, variabile, valore)
        except modello.NonFatto as exc:
            raise NonFatto(str(exc)) from exc
        os.environ[variabile] = valore
        fuori[nome] = "${" + variabile + "}"
    return fuori


def salva_server(
    pack: Path, *, originale: str, nome: str, trasporto: str, url: str,
    descrizione: str, chi_risponde: str, intestazioni: list[tuple[str, str]],
    env: Path | None = None,
) -> None:
    """Un server nuovo (originale vuoto) o il collegamento di uno che c'e'."""
    nome, url = nome.strip(), url.strip()
    if not NOME.match(nome):
        raise NonFatto("Il nome: lettere minuscole, cifre, trattini e _, fino a 40 caratteri.")
    if trasporto not in TRASPORTI_DA_QUI:
        raise NonFatto("Dal cruscotto si aggiungono server sse o streamable_http.")
    if not re.match(r"^https?://[^\s/]+", url):
        raise NonFatto("L'indirizzo del server comincia con http:// o https://.")
    dati = _leggi(pack)
    nomi = {v.get("name") for v in dati.get("servers", [])}
    if originale:
        voce = _voce(dati, originale)
        if voce.get("tipo") or voce.get("transport", "sse") not in TRASPORTI_DA_QUI:
            raise NonFatto("Questo server si cambia nel file, non da qui.")
        if nome != originale and nome in nomi:
            raise NonFatto(f"Un server {nome} c'è già.")
    else:
        if nome in nomi:
            raise NonFatto(f"Un server {nome} c'è già.")
        voce = {"name": nome, "enabled": True, "tools": {}}
        dati.setdefault("servers", []).append(voce)
    vecchie = {k: str(v) for k, v in (voce.get("headers") or {}).items()}
    voce.update({
        "name": nome, "transport": trasporto, "url": url,
        "description": descrizione.strip(), "chi_risponde": chi_risponde.strip(),
    })
    nuove = _intestazioni(nome, intestazioni, vecchie, env)
    if nuove:
        voce["headers"] = nuove
    else:
        voce.pop("headers", None)
    _salva(pack, dati)


def accendi(pack: Path, nome: str, acceso: bool) -> None:
    dati = _leggi(pack)
    _voce(dati, nome)["enabled"] = acceso
    _salva(pack, dati)


def salva_scheda(pack: Path, server: str, tool: str, campi: dict[str, str]) -> None:
    """Etichetta, quando, dopo il risultato e negato di uno strumento. Il
    resto della scheda (riduzione, argomenti fissi) resta com'era."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", tool):
        raise KeyError(tool)
    dati = _leggi(pack)
    voce = _voce(dati, server)
    scheda = (voce.setdefault("tools", {})).setdefault(tool, {})
    normale = {k: str(campi.get(k, "")).replace("\r\n", "\n").strip() for k in CHIAVI_SCHEDA}
    for chiave in ("etichetta", "dopo_il_risultato", "negato"):
        if normale[chiave]:
            scheda[chiave] = normale[chiave]
        else:
            scheda.pop(chiave, None)
    quando = [q.strip() for q in normale["quando"].split(SEPARATORE_QUANDO) if q.strip()]
    if quando:
        scheda["quando"] = quando
    else:
        scheda.pop("quando", None)
    _salva(pack, dati)


# ---------- provare e ricaricare ----------

async def prova(trasporto: str, url: str, intestazioni: list[tuple[str, str]],
                pack: Path | None = None, originale: str = "",
                attesa_s: float = 20.0) -> dict[str, Any]:
    """Gli strumenti che il server offre, prima di salvare.

    Un valore vuoto in un'intestazione usa quello gia' salvato per quel
    server; un valore in chiaro si prova senza scriverlo da nessuna parte.
    """
    if trasporto not in TRASPORTI_DA_QUI or not re.match(r"^https?://", url.strip()):
        return {"ok": False, "errore": "Serve un indirizzo http(s) e un trasporto sse o streamable_http."}
    vecchie: dict[str, str] = {}
    if pack and originale:
        try:
            vecchie = {k: str(v) for k, v in (_voce(_leggi(pack), originale).get("headers") or {}).items()}
        except KeyError:
            pass
    headers = {}
    for nome, valore in intestazioni:
        if nome.strip():
            headers[nome.strip()] = valore.strip() or vecchie.get(nome.strip(), "")
    cfg = {"name": "prova", "transport": trasporto, "url": url.strip(), "headers": headers}
    server = Server(cfg)
    try:
        async def elenca():
            async with server.sessione() as s:
                return await s.list_tools()
        esito = await asyncio.wait_for(elenca(), attesa_s)
    except Exception as exc:  # noqa: BLE001 - l'errore si mostra, non si propaga
        testo = _senza_segreti(f"{type(exc).__name__}: {exc}", cfg)
        for v in headers.values():
            if len(v) >= 4 and "${" not in v:
                testo = testo.replace(v, "***")
        return {"ok": False, "errore": testo[:400] or type(exc).__name__}
    return {"ok": True, "strumenti": [
        {"nome": t.name, "descrizione": (t.description or "")[:200]} for t in esito.tools
    ]}


async def ricarica(stato: Any, pack: Path) -> Registro:
    """Un registro nuovo dal file, al posto del vecchio: il turno dopo lo usa."""
    vecchio = getattr(stato, "mcp", None)
    nuovo = Registro(_file(pack), getattr(vecchio, "parole_vuote", frozenset()))
    nuovo.carica()
    await nuovo.leggi_strumenti()
    stato.mcp = nuovo
    agente = getattr(stato, "agent", None)
    if agente is not None:
        agente.mcp = nuovo
    return nuovo


__all__ = ["elenco", "salva_server", "accendi", "salva_scheda", "prova", "ricarica",
           "NonFatto", "NonSalvato", "variabile_per"]


# ---------- l'email della piattaforma ----------

QUANDO_EMAIL = (
    "**chi vuole scrivere a chi gestisce questo servizio**, o essere ricontattato: "
    "lasciare un messaggio, chiedere un contatto, una richiesta che le pagine non coprono"
)


def campi_dal_modulo(tutti: dict[str, list[str]]) -> list[dict[str, Any]]:
    """I campi in piu', nell'ordine delle righe del modulo. Una riga senza
    nome, o segnata «togli», non c'e'."""
    nomi = tutti.get("campo_nome", [])
    fuori: list[dict[str, Any]] = []
    for i, nome in enumerate(nomi):
        def preso(chiave: str, predefinito: str = "") -> str:
            valori = tutti.get(chiave, [])
            return valori[i] if i < len(valori) else predefinito
        nome = nome.strip()
        if not nome or preso("campo_togli") == "si":
            continue
        campo: dict[str, Any] = {
            "nome": nome,
            "etichetta": preso("campo_etichetta").strip() or nome,
            "tipo": preso("campo_tipo", "testo"),
        }
        if preso("campo_obbligatorio") == "si":
            campo["obbligatorio"] = True
        if preso("campo_dal_modello") == "si":
            campo["dal_modello"] = True
        opzioni = [o.strip() for o in preso("campo_opzioni").split(",") if o.strip()]
        if opzioni:
            campo["opzioni"] = opzioni
        fuori.append(campo)
    return fuori


def salva_email(
    pack: Path, *, originale: str, nome: str, destinatario: str, prefisso: str,
    informativa: str, campi: list[dict[str, Any]], quando: str = "",
) -> None:
    """L'azione email: nuova (originale vuoto) o una che c'e'. Il controllo
    del pack verifica destinatario, informativa e campi."""
    nome = nome.strip()
    if not NOME.match(nome):
        raise NonFatto("Il nome: lettere minuscole, cifre, trattini e _, fino a 40 caratteri.")
    dati = _leggi(pack)
    nomi = {v.get("name") for v in dati.get("servers", [])}
    if originale:
        voce = _voce(dati, originale)
        if voce.get("tipo") != "email":
            raise KeyError(originale)
        if nome != originale and nome in nomi:
            raise NonFatto(f"Uno strumento {nome} c'è già.")
    else:
        if nome in nomi:
            raise NonFatto(f"Uno strumento {nome} c'è già.")
        righe = [q.strip() for q in (quando or QUANDO_EMAIL).replace("\r\n", "\n").split(SEPARATORE_QUANDO) if q.strip()]
        voce = {"name": nome, "tipo": "email", "enabled": True,
                "tools": {"scrivi": {"etichetta": "Preparo il messaggio", "quando": righe}}}
        dati.setdefault("servers", []).append(voce)
    voce.update({
        "name": nome,
        "destinatario": destinatario.strip(),
        "informativa": informativa.replace("\r\n", "\n").strip(),
        "campi": campi,
    })
    if prefisso.strip():
        voce["oggetto_prefisso"] = prefisso.strip()
    else:
        voce.pop("oggetto_prefisso", None)
    _salva(pack, dati)


# La posta: le stesse cinque righe del .env per tutte le azioni email.
POSTA = ("smtp_host", "smtp_port", "smtp_utente", "smtp_mittente")


def salva_posta(campi: dict[str, str], env: Path | None = None) -> None:
    """Server, porta, utente e mittente nel .env; la password solo se scritta."""
    from ..config import settings

    host = campi.get("smtp_host", "").strip()
    porta = campi.get("smtp_port", "").strip() or "587"
    mittente = campi.get("smtp_mittente", "").strip()
    if host and host != "cartella" and not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
        raise NonFatto("Il server di posta è un nome come smtp.esempio.it, oppure «cartella».")
    if not porta.isdigit() or not 0 < int(porta) < 65536:
        raise NonFatto("La porta è un numero, di solito 587 o 465.")
    if mittente and not re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}", mittente):
        raise NonFatto("Il mittente è un indirizzo email.")
    valori = {
        "SMTP_HOST": host, "SMTP_PORT": porta,
        "SMTP_UTENTE": campi.get("smtp_utente", "").strip(), "SMTP_MITTENTE": mittente,
    }
    if campi.get("smtp_password", ""):
        valori["SMTP_PASSWORD"] = campi["smtp_password"]
    for variabile, valore in valori.items():
        try:
            modello.scrivi_variabile(env or modello.ENV, variabile, valore)
        except modello.NonFatto as exc:
            raise NonFatto(str(exc)) from exc
        os.environ[variabile] = valore
    settings.cache_clear()


def posta_attuale() -> dict[str, Any]:
    """Cosa si vede della posta: tutto tranne la password, di cui si dice se c'e'."""
    from ..config import settings

    c = settings()
    return {
        "smtp_host": c.smtp_host, "smtp_port": c.smtp_port, "smtp_utente": c.smtp_utente,
        "smtp_mittente": c.smtp_mittente, "password": bool(c.smtp_password),
    }


async def prova_invio(stato: Any, nome: str) -> dict[str, Any]:
    """Un'email di prova al destinatario dell'azione, con la posta del .env."""
    from ..azioni.invio import InvioFallito, componi, manda
    from ..config import settings

    mcp = getattr(stato, "mcp", None)
    azione = mcp.azione_di(f"{nome}__scrivi") if mcp else None
    if azione is None:
        return {"ok": False, "errore": "Quest'azione non è attiva: accendila o salvala prima."}
    config = settings()
    mittente = config.smtp_mittente or "chatbot@localhost"
    valori = {
        "nome": "Prova dal cruscotto", "email": mittente,
        "oggetto": "Prova di invio dal cruscotto",
        "messaggio": "Questa è un'email di prova: se la leggi, la posta del chatbot funziona.",
        "consenso": "sì",
    }
    msg = componi(mittente=mittente, destinatario=azione.destinatario, prefisso=azione.oggetto_prefisso,
                  campi=azione.campi, valori=valori,
                  chatbot=(getattr(getattr(stato, "wiki_config", None), "aspetto", {}) or {}).get("nome") or "knobot")
    pack = getattr(stato, "pack", None)
    try:
        dove = await manda(msg, config, config.log_path / (nome_pack(pack) if pack else "pack") / "posta")
    except InvioFallito as exc:
        return {"ok": False, "errore": str(exc)}
    if config.smtp_host == "cartella":
        return {"ok": True, "messaggio": f"Scritta nella cartella: {Path(dove).name}"}
    return {"ok": True, "messaggio": f"Mandata a {azione.destinatario}: controlla la casella."}
