"""Configurazione del backend: tutto da ambiente, niente costanti nel codice."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def cartella_dati() -> Path | None:
    """La cartella dati di un'installazione (`KNOBOT_DATI`), o nessuna.

    Nel contenitore e' `/dati`, montata dal VPS: dentro il motore tiene la
    configurazione (`config/`: `.env`, installazioni, profili), il pack
    (`pack/`) e i log (`logs/`), e la copia di sicurezza e' una cartella sola.
    Il cruscotto riscrive `.env` e `modelli.json` sostituendo il file intero,
    e un file montato da solo nel contenitore non si sostituisce: una
    cartella si'. In sviluppo non c'e', e tutto sta dove stava.
    """
    valore = os.environ.get("KNOBOT_DATI", "").strip()
    return Path(valore).expanduser() if valore else None


def env_file() -> Path:
    """Il `.env` che si legge e che il cruscotto scrive."""
    dati = cartella_dati()
    return dati / "config" / ".env" if dati else ROOT / ".env"


# Dove stanno le cose, dentro la cartella dati.
NELLA_CARTELLA_DATI = {
    "modelli_file": "config/modelli.json",
    "installations_file": "config/installations.json",
    "log_dir": "logs",
    "pack_dir": "pack",
}


def prepara_cartella_dati() -> None:
    """Le cartelle della cartella dati, e i profili del motore come punto di
    partenza se non ce ne sono ancora: al primo avvio e' vuota."""
    dati = cartella_dati()
    if dati is None:
        return
    for sotto in ("config", "pack", "logs"):
        (dati / sotto).mkdir(parents=True, exist_ok=True)
    profili_dati = dati / NELLA_CARTELLA_DATI["modelli_file"]
    if not profili_dati.exists() and (ROOT / "modelli.json").is_file():
        profili_dati.write_text((ROOT / "modelli.json").read_text(encoding="utf-8"), encoding="utf-8")

# Versione del contratto degli eventi SSE, riportata in ogni evento `meta`.
# Si incrementa solo per un cambiamento incompatibile: aggiungere un tipo di
# evento non lo e', perche' i client ignorano quelli che non conoscono.
SSE_CONTRACT_VERSION = 1


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    def __init__(self, **valori) -> None:
        # Il `.env` si sceglie a ogni lettura: con una cartella dati sta li'.
        valori.setdefault("_env_file", env_file())
        super().__init__(**valori)

    @model_validator(mode="before")
    @classmethod
    def _dalla_cartella_dati(cls, valori):
        """Con una cartella dati, i percorsi non dati altrimenti stanno li'
        dentro. Una variabile esplicita, come PACK_DIR, vince ancora."""
        dati = cartella_dati()
        if dati is not None and isinstance(valori, dict):
            for campo, sotto in NELLA_CARTELLA_DATI.items():
                if not str(valori.get(campo) or "").strip():
                    valori[campo] = str(dati / sotto)
        return valori

    # Endpoint OpenAI-compatible: LM Studio, Ollama, vLLM o un provider remoto.
    llm_base_url: str = "http://localhost:1234/v1"
    llm_api_key: str = "lm-studio"
    # Vuoto significa "usa il modello attualmente caricato": LM Studio lo
    # accetta, ed evita di dover riscrivere il .env a ogni cambio di modello.
    llm_model: str = ""
    llm_temperature: float = 0.2
    # I modelli di ragionamento spendono gran parte del budget a pensare:
    # con un tetto basso la risposta visibile resta vuota.
    llm_max_tokens: int = 8000
    llm_timeout_s: float = 120.0
    # Campi in piu' per il corpo della richiesta, dal profilo (`parametri`).
    llm_parametri: dict = {}
    # Il ragionamento nascosto, compito per compito: se il modello ragiona
    # quando sceglie lo strumento, quando scrive la risposta, quando distilla
    # la wiki. Vero = come fa il servizio. Per spegnerlo serve sapere come lo
    # chiede quel servizio (`senza_ragionamento`): ognuno ha la sua chiave.
    llm_ragiona_scelta: bool = True
    llm_ragiona_risposta: bool = True
    llm_ragiona_wiki: bool = True
    llm_senza_ragionamento: dict = {}

    # Il profilo del modello, per nome, da `modelli.json`: dove si lavora
    # decide quale modello si puo' usare (un servizio interno in ufficio,
    # un provider europeo in produzione, LM Studio sul portatile), e cambiarlo
    # deve essere una riga. Vuoto: valgono le LLM_* qui sopra, come prima.
    modello: str = ""
    # Il profilo per la wiki e per il giudice della valutazione, se diverso:
    # lavorano di rado e conta la qualita' piu' del tempo; il chatbot risponde
    # a ogni domanda. Le persone le vedono tutti e due: il giudice rilegge le
    # conversazioni scelte, e il widget dice dove girano entrambi.
    # Vuoto: lo stesso del chatbot.
    modello_wiki: str = ""
    modelli_file: Path = Path("modelli.json")

    installations_file: Path = Path("installations.json")

    # Il widget compilato (`npm --prefix widget run build`): il backend lo
    # serve a /widget/knobot.js, cosi' un sito lo carica dallo stesso
    # indirizzo a cui parla, e per provarlo basta il backend.
    widget_file: Path = Path("widget/dist/knobot.js")
    # L'indirizzo con cui i siti raggiungono il backend: dietro il reverse
    # proxy non e' quello che vede il cruscotto. Lo usa il codice per i siti.
    backend_url_pubblico: str = ""

    # Il registro delle conversazioni: un file al giorno per pack, fuori dal
    # pack, perche' le conversazioni sono dell'installazione e non del
    # dominio. Si conserva per `log_giorni` giorni.
    log_dir: Path = Path("logs")
    log_giorni: int = 90

    # L'accesso al cruscotto (Fase 10): le tre righe le stampa
    # `python -m backend.app.admin password`. Vuote, il cruscotto dice come
    # configurarlo e non apre nessuna pagina.
    # La posta dello strumento email (Fase 11). SMTP_HOST=cartella scrive le
    # email come file in logs/<pack>/posta/ invece di mandarle.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_utente: str = ""
    smtp_password: str = ""
    smtp_mittente: str = ""

    admin_utente: str = ""
    admin_password_hash: str = ""
    admin_segreto: str = ""

    # La cartella del pack: la LLM wiki e la configurazione del chatbot che
    # questo processo serve. La piattaforma e' una sola, i pack stanno nei
    # loro repository. Nessun default: un default dovrebbe nominare un
    # dominio, e la piattaforma non ne conosce nessuno.
    # Testo e non Path: un PACK_DIR vuoto deve dire «manca», non diventare
    # la cartella corrente.
    pack_dir: str = ""

    # Un giro di strumenti e non un ciclo: con una chiamata di rete che a
    # cache fredda puo' durare cinquantatre secondi, dodici iterazioni
    # renderebbero il tempo di un turno illeggibile. La decisione che
    # misuriamo resta intera — chiamare o non chiamare.
    giri_strumenti: int = 1
    # Scalda la cache del server all'avvio, una chiamata per strumento: i
    # centri specializzati hanno preso 53 secondi alla prima chiamata e 0,1
    # alla seconda, e quei 53 secondi non li deve pagare chi scrive.
    mcp_scalda: bool = True
    # Le pagine recuperate piu' il prompt stanno sotto questa misura.
    # Sotto, le risposte falliscono in modo poco leggibile.
    contesto_minimo: int = 16384

    @property
    def log_path(self) -> Path:
        p = self.log_dir
        return p if p.is_absolute() else ROOT / p

    @property
    def installations_path(self) -> Path:
        p = self.installations_file
        return p if p.is_absolute() else ROOT / p

    @property
    def widget_path(self) -> Path:
        p = self.widget_file
        return p if p.is_absolute() else ROOT / p

    @property
    def pack_path(self) -> Path:
        return pack_path(self.pack_dir)

    @property
    def mcp_servers_path(self) -> Path:
        """Il registro dei server MCP del pack. I segreti stanno in `.env`:
        li' dentro compaiono i nomi delle variabili."""
        return self.pack_path / "mcp_servers.json"


class PackMancante(RuntimeError):
    """Il processo non sa quale chatbot servire."""


def pack_path(valore: Path | str | None) -> Path:
    """La cartella del pack, controllata: senza, non si parte.

    Fermarsi qui e' meglio che partire con una wiki vuota, che risponderebbe
    «su questo non abbiamo nulla» a ogni domanda senza che nessuno capisca
    perche'.
    """
    if not valore or not str(valore).strip():
        raise PackMancante(
            "PACK_DIR non e' impostato: indica nel .env la cartella del pack "
            "da servire (quella che contiene pack.json)."
        )
    p = Path(valore).expanduser()
    p = p if p.is_absolute() else ROOT / p
    if not (p / "pack.json").is_file():
        raise PackMancante(f"{p} non e' un pack: manca pack.json.")
    return p.resolve()


class ProfiloMancante(RuntimeError):
    """Il profilo del modello chiesto non c'e', o gli manca la chiave."""


# Cosa un profilo puo' dire, e il campo di Settings che sovrascrive.
_CAMPI_DEL_PROFILO = {
    "base_url": "llm_base_url",
    "modello": "llm_model",
    "temperatura": "llm_temperature",
    "max_tokens": "llm_max_tokens",
    "timeout_s": "llm_timeout_s",
    "parametri": "llm_parametri",
    "senza_ragionamento": "llm_senza_ragionamento",
}

# Quante volte si riprova il modello quando il servizio risponde «troppe
# richieste» o «non disponibile», e quanti secondi si aspettano in tutto per
# una chiamata. Il chatbot ha una persona che aspetta davanti al widget; la
# wiki, la valutazione e il banco no, e una sorgente saltata costa un lancio
# in piu'. Roberto, 28 novembre 2026: 2 tentativi entro 10 secondi per il
# chatbot. «Prova il collegamento» non riprova: dice com'e' il servizio ora.
RIPROVA = {
    "chatbot": {"tentativi": 2, "attesa_max_s": 10.0},
    "lavori": {"tentativi": 4, "attesa_max_s": 120.0},
}


# I compiti per cui il ragionamento si accende o si spegne, e il loro campo.
COMPITI = {
    "scelta": "llm_ragiona_scelta",
    "risposta": "llm_ragiona_risposta",
    "wiki": "llm_ragiona_wiki",
}


def profili(file: Path) -> dict[str, dict]:
    """I profili dichiarati in `modelli.json`; le chiavi che cominciano con
    `//` sono commenti."""
    p = file if file.is_absolute() else ROOT / file
    if not p.is_file():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if not k.startswith("//")}


def _variabile(nome: str) -> str:
    """Una variabile d'ambiente, o del `.env`: le chiavi dei servizi stanno
    li', e il profilo ne dice solo il nome."""
    return os.environ.get(nome) or (dotenv_values(env_file()).get(nome) or "")


def applica_profilo(config: Settings) -> Settings:
    """Le impostazioni con il profilo scelto da MODELLO applicato sopra."""
    nome = config.modello.strip()
    if not nome:
        return config
    tutti = profili(config.modelli_file)
    if nome not in tutti:
        noti = ", ".join(sorted(tutti)) or "nessuno"
        raise ProfiloMancante(
            f"MODELLO={nome}: il profilo non c'e' in {config.modelli_file} "
            f"(profili dichiarati: {noti})."
        )
    profilo = tutti[nome]
    if not str(profilo.get("base_url", "")).strip():
        raise ProfiloMancante(f"il profilo {nome} non dice l'indirizzo del servizio (base_url).")
    cambia = {campo: profilo[k] for k, campo in _CAMPI_DEL_PROFILO.items() if k in profilo}
    for compito, valore in (profilo.get("ragionamento") or {}).items():
        if compito not in COMPITI:
            raise ProfiloMancante(
                f"il profilo {nome} parla del ragionamento per «{compito}»: "
                f"i compiti sono {', '.join(COMPITI)}."
            )
        cambia[COMPITI[compito]] = bool(valore)
    spenti = [c for c in COMPITI if not cambia.get(COMPITI[c], True)]
    if spenti and not profilo.get("senza_ragionamento"):
        raise ProfiloMancante(
            f"il profilo {nome} spegne il ragionamento ({', '.join(spenti)}) "
            f"ma non dice come si spegne su quel servizio (senza_ragionamento)."
        )
    if profilo.get("chiave"):
        chiave = _variabile(profilo["chiave"])
        if not chiave:
            raise ProfiloMancante(
                f"il profilo {nome} legge la chiave da {profilo['chiave']}, "
                f"che nel .env non c'e'."
            )
        cambia["llm_api_key"] = chiave
    return config.model_copy(update=cambia)


# La variabile del .env che ogni campo del profilo rende inutile.
_VARIABILI_DEL_PROFILO = {
    "base_url": "LLM_BASE_URL",
    "modello": "LLM_MODEL",
    "temperatura": "LLM_TEMPERATURE",
    "max_tokens": "LLM_MAX_TOKENS",
    "timeout_s": "LLM_TIMEOUT_S",
}


def ignorate_dal_profilo(config: Settings) -> list[str]:
    """Le righe del .env che il profilo scavalca, dette per nome.

    Con un profilo attivo, `LLM_MODEL=balanced` nel .env non conta: vale il
    modello del profilo. Il 21 novembre 2026 il backend ha girato su `top`
    mentre il .env diceva `balanced`, e niente lo segnalava. Il valore di una
    chiave non si scrive mai: solo il suo nome.
    """
    nome = config.modello.strip()
    if not nome:
        return []
    profilo = profili(config.modelli_file).get(nome, {})
    fuori = []
    for campo, variabile in _VARIABILI_DEL_PROFILO.items():
        valore = _variabile(variabile)
        if campo in profilo and valore and valore != str(profilo[campo]):
            fuori.append(
                f"{variabile}={valore} e' ignorato: vale il profilo {nome} "
                f"({campo} {profilo[campo]!r})"
            )
    if profilo.get("chiave") and _variabile("LLM_API_KEY"):
        fuori.append(
            f"LLM_API_KEY e' ignorato: il profilo {nome} legge la chiave da "
            f"{profilo['chiave']}"
        )
    return fuori


def usa_profilo(nome: str, wiki: bool = False) -> None:
    """Sceglie il profilo per questo processo, sopra il .env: per i comandi
    che misurano un modello senza riscrivere il .env. Con `wiki`, quello
    della wiki."""
    os.environ["MODELLO_WIKI" if wiki else "MODELLO"] = nome
    settings.cache_clear()


@lru_cache
def settings() -> Settings:
    return applica_profilo(Settings())


def nome_profilo_wiki(config: Settings) -> str:
    """Il profilo della wiki: il suo, o quello del chatbot."""
    return config.modello_wiki.strip() or config.modello.strip()


def settings_wiki() -> Settings:
    """Le impostazioni con il profilo della wiki al posto di quello del
    chatbot. Non si tiene in memoria: il cruscotto lo cambia mentre gira."""
    base = Settings()
    return applica_profilo(base.model_copy(update={"modello": nome_profilo_wiki(base)}))


# A cosa serve ciascun modello, per chi legge le informazioni del widget.
USI = ("chatbot", "wiki")


def dove_girano(config: Settings | None = None) -> list[dict[str, str]]:
    """Chi fa girare i modelli in uso e in quale paese, dai profili: quello
    del chatbot e, se e' diverso, quello della wiki e della valutazione.

    Solo fornitore e paese: l'indirizzo del servizio e la chiave non
    escono. Senza profilo, o con un profilo che non lo dice, i campi sono
    vuoti, e il controllo del pack lo segnala.
    """
    config = config or settings()
    tutti = profili(config.modelli_file)
    nomi = {"chatbot": config.modello.strip(), "wiki": nome_profilo_wiki(config)}
    fuori = []
    for uso in USI:
        nome = nomi[uso]
        if uso == "wiki" and nome == nomi["chatbot"]:
            continue
        p = tutti.get(nome, {}) if nome else {}
        fuori.append({
            "uso": uso,
            "profilo": nome,
            "fornitore": " ".join(str(p.get("fornitore", "")).split()),
            "paese": " ".join(str(p.get("paese", "")).split()),
        })
    return fuori
