"""Il modello, dal cruscotto: quale profilo, quanto ragiona, con che chiave.

Ogni cambio vale subito e sopravvive al riavvio: si scrive dove lo leggerebbe
un avvio (`MODELLO` nel `.env`, `ragionamento` in `modelli.json`) e si
ricostruisce il client del modello nel processo.

Le chiavi dei servizi vanno solo nel `.env`, che non sta nel repository:
`modelli.json` ne riceve il nome, e nessuna pagina le rilegge. Il cruscotto
sa dire soltanto se una chiave c'e'.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import COMPITI, RIPROVA, ROOT, ProfiloMancante, Settings, _variabile, env_file, applica_profilo, profili, settings
from ..llm.client import LLMClient, LLMError, dal_profilo

# Il .env che un avvio leggerebbe. Una variabile di modulo: i test la spostano.
ENV = env_file()

NOME_VALIDO = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# Il limite di token di una risposta: sotto, un modello di ragionamento non
# arriva mai a scrivere; sopra, nessun servizio lo accetta.
TOKEN_MINIMI, TOKEN_MASSIMI = 256, 200_000
DOMANDA_DI_PROVA = "Rispondi soltanto con la parola: pronto."


class NonFatto(ValueError):
    """Un cambio rifiutato, con il motivo da mostrare."""


@dataclass(frozen=True)
class Profilo:
    nome: str
    base_url: str
    modello: str
    chiave: str          # il NOME della variabile, mai il valore
    chiave_presente: bool
    ragionamento: dict[str, bool]
    sa_spegnere: bool    # dice come si spegne il ragionamento su quel servizio
    nota: str
    fornitore: str       # chi fa girare il modello: lo legge chi usa il chatbot
    paese: str           # dove
    attivo: bool         # il profilo del chatbot
    per_wiki: bool = False   # scelto apposta per la wiki e la valutazione
    max_tokens: int | None = None   # il limite del profilo; None: quello del .env


# ---------- i file ----------

def file_modelli(config: Settings | None = None) -> Path:
    p = (config or settings()).modelli_file
    return p if p.is_absolute() else ROOT / p


def _scrivi(path: Path, testo: str) -> None:
    """Scrittura atomica, con i permessi del file che sostituisce: il `.env`
    resta leggibile solo da chi lo era."""
    modo = path.stat().st_mode & 0o777 if path.exists() else 0o600
    temp = path.with_name(f".{path.name}.nuovo")
    temp.write_text(testo, encoding="utf-8")
    os.chmod(temp, modo)
    temp.replace(path)


def _leggi_modelli(path: Path) -> dict[str, Any]:
    """Il file intero, commenti compresi: si riscrive com'era, tranne il pezzo cambiato."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _scrivi_modelli(path: Path, dati: dict[str, Any]) -> None:
    _scrivi(path, json.dumps(dati, indent=2, ensure_ascii=False) + "\n")


def scrivi_variabile(env: Path, nome: str, valore: str) -> None:
    """Mette `NOME=valore` nel `.env`: sostituisce la riga se c'e', se no la aggiunge.

    Il valore va fra apici singoli: `python-dotenv` li legge alla lettera.
    """
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", nome):
        raise NonFatto(f"«{nome}» non è un nome di variabile.")
    if any(c in valore for c in "'\n\r"):
        raise NonFatto("Il valore non può contenere apici o a capo.")
    righe = env.read_text(encoding="utf-8").splitlines() if env.is_file() else []
    nuova = f"{nome}='{valore}'" if valore else f"{nome}="
    for i, riga in enumerate(righe):
        if re.match(rf"\s*(export\s+)?{nome}\s*=", riga):
            righe[i] = nuova
            break
    else:
        righe.append(nuova)
    _scrivi(env, "\n".join(righe) + "\n")


def nome_della_chiave(profilo: str) -> str:
    """La variabile del .env per la chiave di un profilo nuovo: `MIO-SERVIZIO` → `MIO_SERVIZIO_API_KEY`."""
    return re.sub(r"[^A-Z0-9]+", "_", profilo.upper()).strip("_") + "_API_KEY"


# ---------- leggere ----------

def elenco(config: Settings | None = None) -> list[Profilo]:
    config = config or settings()
    attivo = config.modello.strip()
    wiki = config.modello_wiki.strip()
    fuori = []
    for nome, p in profili(config.modelli_file).items():
        chiave = str(p.get("chiave") or "")
        ragiona = p.get("ragionamento") or {}
        fuori.append(Profilo(
            nome=nome,
            base_url=str(p.get("base_url", "")),
            modello=str(p.get("modello", "")),
            chiave=chiave,
            chiave_presente=bool(chiave and _variabile(chiave)),
            ragionamento={c: bool(ragiona.get(c, True)) for c in COMPITI},
            sa_spegnere=bool(p.get("senza_ragionamento")),
            nota=str(p.get("//", "")),
            fornitore=str(p.get("fornitore", "")),
            paese=str(p.get("paese", "")),
            attivo=nome == attivo,
            per_wiki=nome == wiki,
            max_tokens=_intero(p.get("max_tokens")),
        ))
    return fuori


def _intero(valore: Any) -> int | None:
    try:
        return int(valore) if valore not in (None, "") else None
    except (TypeError, ValueError):
        return None


def token_predefiniti() -> int:
    """Il limite per i profili che non ne dicono uno: `LLM_MAX_TOKENS` nel
    `.env`, o quello del motore."""
    return Settings().llm_max_tokens


def chiavi_note(config: Settings | None = None) -> list[str]:
    """I nomi delle variabili gia' usate dai profili: un profilo nuovo sullo
    stesso servizio puo' riusarne una."""
    return sorted({p.chiave for p in elenco(config) if p.chiave})


# ---------- cambiare ----------

def _config_di(nome: str) -> Settings:
    """Le impostazioni come sarebbero con quel profilo; ProfiloMancante se non regge."""
    return applica_profilo(Settings(modello=nome))


def attiva(stato: Any, nome: str, env: Path | None = None) -> None:
    """Il profilo diventa quello attivo: subito nel processo, e nel .env per il riavvio."""
    if nome not in profili(settings().modelli_file):
        raise NonFatto(f"Il profilo {nome} non c'è.")
    try:
        _config_di(nome)
    except ProfiloMancante as exc:
        raise NonFatto(str(exc)) from exc
    scrivi_variabile(env or ENV, "MODELLO", nome)
    # L'ambiente vince sul .env: senza questa riga un MODELLO messo
    # all'avvio terrebbe il processo sul profilo di prima.
    os.environ["MODELLO"] = nome
    settings.cache_clear()
    ricostruisci(stato)


def attiva_wiki(nome: str, env: Path | None = None) -> None:
    """Il profilo per la wiki e il giudice della valutazione: si scrive in
    `MODELLO_WIKI`, e vale dal prossimo lavoro. Vuoto: lo stesso del chatbot.

    Il client del chatbot non cambia: i lavori della wiki girano in un
    processo loro, che legge il profilo quando parte.
    """
    nome = nome.strip()
    if nome:
        if nome not in profili(settings().modelli_file):
            raise NonFatto(f"Il profilo {nome} non c'è.")
        try:
            _config_di(nome)
        except ProfiloMancante as exc:
            raise NonFatto(str(exc)) from exc
    scrivi_variabile(env or ENV, "MODELLO_WIKI", nome)
    os.environ["MODELLO_WIKI"] = nome
    settings.cache_clear()


def _breve(testo: str, cosa: str) -> str:
    testo = " ".join(testo.split())
    if len(testo) > 120:
        raise NonFatto(f"{cosa}: al massimo 120 caratteri, è una riga che si legge nel widget.")
    return testo


def dove(nome: str, fornitore: str, paese: str) -> None:
    """Chi fa girare il modello del profilo e in quale paese: si scrive in
    `modelli.json`, e il widget lo mostra dal turno dopo."""
    path = file_modelli()
    dati = _leggi_modelli(path)
    if nome.startswith("//") or nome not in dati:
        raise NonFatto(f"Il profilo {nome} non c'è.")
    voce = dati[nome]
    for chiave, valore in (("fornitore", _breve(fornitore, "Il fornitore")), ("paese", _breve(paese, "Il paese"))):
        if valore:
            voce[chiave] = valore
        else:
            voce.pop(chiave, None)
    _scrivi_modelli(path, dati)


def _limite(testo: str) -> int | None:
    """Il limite scritto nel modulo: vuoto vuol dire quello del `.env`."""
    testo = testo.strip().replace(".", "").replace(" ", "")
    if not testo:
        return None
    if not testo.isdigit():
        raise NonFatto("Il limite di token è un numero intero, per esempio 16000.")
    valore = int(testo)
    if not TOKEN_MINIMI <= valore <= TOKEN_MASSIMI:
        raise NonFatto(f"Il limite di token va da {TOKEN_MINIMI} a {TOKEN_MASSIMI}.")
    return valore


def limite_token(stato: Any, nome: str, testo: str) -> None:
    """Il limite di token di un profilo, in `modelli.json`; vuoto, lo toglie
    e vale quello del `.env`. Il chatbot lo usa dal turno dopo, la wiki dal
    prossimo lavoro."""
    path = file_modelli()
    dati = _leggi_modelli(path)
    if nome.startswith("//") or nome not in dati:
        raise NonFatto(f"Il profilo {nome} non c'è.")
    valore = _limite(testo)
    if valore is None:
        dati[nome].pop("max_tokens", None)
    else:
        dati[nome]["max_tokens"] = valore
    _scrivi_modelli(path, dati)
    if nome == settings().modello.strip():
        settings.cache_clear()
        ricostruisci(stato)


def ragionamento(stato: Any, nome: str, scelte: dict[str, bool]) -> None:
    """Accende o spegne il ragionamento di un profilo, compito per compito."""
    path = file_modelli()
    dati = _leggi_modelli(path)
    if nome.startswith("//") or nome not in dati:
        raise NonFatto(f"Il profilo {nome} non c'è.")
    profilo = dati[nome]
    nuovo = {c: bool(scelte.get(c, False)) for c in COMPITI}
    spenti = [c for c, acceso in nuovo.items() if not acceso]
    if spenti and not profilo.get("senza_ragionamento"):
        raise NonFatto(
            f"Il profilo {nome} non dice come si spegne il ragionamento su quel "
            f"servizio (senza_ragionamento): non si può spegnere per "
            f"{', '.join(spenti)}. Va aggiunto a mano in modelli.json, dopo averlo provato."
        )
    profilo["ragionamento"] = nuovo
    _scrivi_modelli(path, dati)
    if nome == settings().modello.strip():
        settings.cache_clear()
        ricostruisci(stato)


def nuovo(
    nome: str, base_url: str, modello: str, chiave: str = "", riusa: str = "",
    env: Path | None = None, fornitore: str = "", paese: str = "", max_tokens: str = "",
) -> str:
    """Un profilo nuovo in `modelli.json`; la chiave, se c'e', nel .env.

    Restituisce il nome della variabile in cui sta la chiave (o vuoto).
    Il profilo non si attiva: prima si prova il collegamento.
    """
    nome, base_url, modello, chiave = nome.strip(), base_url.strip(), modello.strip(), chiave.strip()
    if not NOME_VALIDO.match(nome):
        raise NonFatto("Il nome: lettere minuscole, cifre e trattini, fino a 40 caratteri.")
    path = file_modelli()
    dati = _leggi_modelli(path)
    if nome in dati:
        raise NonFatto(f"Un profilo {nome} c'è già.")
    if not re.match(r"^https?://[^\s/]+", base_url):
        raise NonFatto("L'indirizzo del servizio comincia con http:// o https://.")
    voce: dict[str, Any] = {"base_url": base_url, "modello": modello}
    limite = _limite(max_tokens)
    if limite is not None:
        voce["max_tokens"] = limite
    for campo, valore in (("fornitore", _breve(fornitore, "Il fornitore")), ("paese", _breve(paese, "Il paese"))):
        if valore:
            voce[campo] = valore
    variabile = ""
    if chiave:
        variabile = nome_della_chiave(nome)
        if _variabile(variabile):
            raise NonFatto(
                f"Nel .env c'è già {variabile}: non la si sovrascrive da qui. "
                f"Riusala, o scegli un altro nome per il profilo."
            )
        scrivi_variabile(env or ENV, variabile, chiave)
        os.environ[variabile] = chiave
    elif riusa:
        if riusa not in chiavi_note():
            raise NonFatto(f"{riusa} non è fra le chiavi dei profili.")
        variabile = riusa
    if variabile:
        voce["chiave"] = variabile
    dati[nome] = voce
    _scrivi_modelli(path, dati)
    return variabile


# ---------- nel processo ----------

def ricostruisci(stato: Any) -> None:
    """Il client nuovo al posto del vecchio: il turno dopo lo usa.

    Il vecchio si chiude piu' tardi, quando i turni gia' partiti con lui
    hanno avuto il tempo di finire.
    """
    config = settings()
    vecchio = getattr(stato, "llm", None)
    llm = dal_profilo(config, **RIPROVA["chatbot"])
    stato.llm = llm
    agente = getattr(stato, "agent", None)
    if agente is not None:
        agente.llm = llm
    if vecchio is not None:
        try:
            asyncio.get_running_loop().create_task(_chiudi_dopo(vecchio, config.llm_timeout_s + 5))
        except RuntimeError:
            pass


async def _chiudi_dopo(client: LLMClient, secondi: float) -> None:
    await asyncio.sleep(secondi)
    await client.aclose()


async def prova(nome: str, client: LLMClient | None = None) -> dict[str, Any]:
    """Una domanda breve al profilo, senza attivarlo: il tempo e la risposta."""
    try:
        config = _config_di(nome)
    except ProfiloMancante as exc:
        return {"ok": False, "errore": str(exc)}
    # Senza ragionamento, se il servizio sa spegnerlo: e' una prova del
    # collegamento, non del modello.
    llm = client or dal_profilo(
        config, max_tokens=400, timeout_s=min(config.llm_timeout_s, 60.0),
        ragiona={"prova": not config.llm_senza_ragionamento},
    )
    partito = time.monotonic()
    testo = ""
    try:
        async for evento in llm.stream(
            [{"role": "user", "content": DOMANDA_DI_PROVA}], compito="prova"
        ):
            if evento["type"] == "message":
                testo = str(evento["message"].get("content") or "")
    except LLMError as exc:
        return {"ok": False, "errore": str(exc), "secondi": round(time.monotonic() - partito, 1)}
    finally:
        if client is None:
            await llm.aclose()
    return {
        "ok": True,
        "secondi": round(time.monotonic() - partito, 1),
        "risposta": testo.strip()[:300] or "(vuota)",
        "modello": config.llm_model or "quello caricato",
    }
