"""Registro multi-server MCP.

I server sono dichiarati in `mcp_servers.json`: aggiungerne uno non richiede
codice. I tool sono esposti al modello con nome qualificato `<server>__<tool>`,
perche' due server possono chiamare `search` la stessa cosa.

Ogni chiamata apre una sessione nuova. Un server remoto dietro reverse proxy
chiude le connessioni SSE inattive, e una sessione tenuta aperta si
rivelerebbe stantia proprio nel momento in cui serve.

Un server che non risponde non azzera l'agente: viene registrato fra gli
errori, i suoi strumenti non esistono, e il turno prosegue sulla sola wiki.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client

from ..config import env_file
from ..azioni import campi as campi_azione
from ..azioni import email
from .riduzione import Ridotto, riduci

log = logging.getLogger("knobot")

SEP = "__"
_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _ambiente() -> dict[str, str]:
    """Le variabili disponibili: quelle del processo e quelle di `.env`.

    Il resto della configurazione legge `.env` attraverso pydantic-settings, e
    guardare solo `os.environ` farebbe funzionare il registro soltanto quando
    qualcuno si ricorda di esportarlo a mano — il che si presenta come un
    server irraggiungibile, non come una variabile mancante.
    """
    valori: dict[str, str] = {}
    percorso = env_file()
    if percorso.exists():
        for riga in percorso.read_text(encoding="utf-8").splitlines():
            riga = riga.strip()
            if not riga or riga.startswith("#") or "=" not in riga:
                continue
            chiave, valore = riga.split("=", 1)
            valori[chiave.strip()] = valore.strip().strip('"').strip("'")
    valori.update(os.environ)  # il processo vince su `.env`, come altrove
    return valori


def _espandi(valore: Any, ambiente: dict[str, str] | None = None) -> Any:
    """Risolve i `${VAR}`.

    I segreti stanno in `.env`, che non e' versionato: nel file dichiarato
    compare il nome della variabile, non il suo valore.
    """
    ambiente = ambiente if ambiente is not None else _ambiente()
    if isinstance(valore, str):
        return _ENV.sub(lambda m: ambiente.get(m.group(1), ""), valore)
    if isinstance(valore, dict):
        return {k: _espandi(v, ambiente) for k, v in valore.items()}
    if isinstance(valore, list):
        return [_espandi(v, ambiente) for v in valore]
    return valore


def _senza_segreti(testo: str, cfg: dict[str, Any]) -> str:
    """Il messaggio d'errore, con i valori sostituiti cancellati.

    Il primo errore di questa fase — un token vuoto — ha stampato
    l'intestazione dentro `/health`. Con un token vero l'avrebbe pubblicato.
    Un segreto non compare in un log perche' nessuno lo ha scritto a mano: va
    tolto da cio' che si stampa.
    """
    ambiente = _ambiente()
    segreti = {
        ambiente[m]
        for valore in json.dumps(cfg).split('"')
        for m in _ENV.findall(valore)
        if ambiente.get(m)
    }
    for segreto in sorted(segreti, key=len, reverse=True):
        if len(segreto) >= 4:
            testo = testo.replace(segreto, "***")
    return testo



@dataclass(frozen=True)
class Scheda:
    """Cosa il progetto dichiara di uno strumento, oltre a cio' che dice lui."""

    negato: str = ""          # motivo del diniego; vuoto significa ammesso
    argomenti_fissi: dict[str, Any] = field(default_factory=dict)
    riduzione: dict[str, Any] = field(default_factory=dict)
    etichetta: str = ""
    # Le situazioni in cui la risposta sta in questo strumento e non nelle
    # pagine: il motore le mette davanti al modello quando gli chiede quale
    # strumento serve. E cosa fare del risultato quando arriva. Stanno qui perche'
    # sono di questo strumento: un altro ne avra' altre, e il motore non deve
    # sapere ne' cosa sia un criterio di eleggibilita' ne' cosa sia un
    # attributo di un dispositivo.
    quando: tuple[str, ...] = ()
    dopo_il_risultato: str = ""

    @property
    def ammesso(self) -> bool:
        return not self.negato


class Server:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.nome: str = cfg["name"]
        self.trasporto: str = cfg.get("transport", "sse")
        self.descrizione: str = cfg.get("description", "")
        # Come il motore lo nomina parlando al modello: «il registro delle
        # sperimentazioni», «il sistema di controllo». Senza, «lo strumento».
        self.chi_risponde: str = cfg.get("chi_risponde", "") or "lo strumento"
        self.schede: dict[str, Scheda] = {
            nome: Scheda(
                negato=str(dati.get("negato", "")),
                argomenti_fissi=dict(dati.get("argomenti_fissi", {})),
                riduzione=dict(dati.get("riduzione", {})),
                etichetta=str(dati.get("etichetta", "")),
                quando=tuple(dati.get("quando", ())),
                dopo_il_risultato=str(dati.get("dopo_il_risultato", "")),
            )
            for nome, dati in (cfg.get("tools") or {}).items()
        }
        self.cfg = cfg

    def scheda(self, tool: str) -> Scheda:
        return self.schede.get(tool, Scheda())

    @asynccontextmanager
    async def sessione(self, attesa: float | None = None):
        """Una sessione col server. `attesa` allunga il tempo concesso alla
        risposta: serve solo agli scarichi grossi, che il server calcola in
        minuti — in conversazione un'attesa lunga sarebbe una persona che
        guarda un puntino."""
        cfg = _espandi(self.cfg)
        if self.trasporto == "stdio":
            params = StdioServerParameters(
                command=cfg["command"],
                args=cfg.get("args", []),
                env={**os.environ, **cfg.get("env", {})},
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    yield s
        elif self.trasporto == "streamable_http":
            # Il nome della funzione e la sua firma sono cambiati con l'SDK:
            # non prende piu' le intestazioni, prende un client httpx che le
            # porta. Questo ramo non era mai stato esercitato — nessuno dei
            # nostri server usa questo trasporto — e sarebbe esploso con un
            # ImportError al primo che lo avesse usato.
            import httpx2
            from mcp.client.streamable_http import streamable_http_client

            cliente = httpx2.AsyncClient(
                headers=cfg.get("headers") or {},
                timeout=httpx2.Timeout(attesa or 300.0),
            )
            try:
                async with streamable_http_client(cfg["url"], http_client=cliente) as flussi:
                    async with ClientSession(flussi[0], flussi[1]) as s:
                        await s.initialize()
                        yield s
            finally:
                await cliente.aclose()
        elif self.trasporto == "sse":
            async with sse_client(
                cfg["url"],
                headers=cfg.get("headers"),
                **({"sse_read_timeout": attesa} if attesa else {}),
            ) as (read, write):
                async with ClientSession(read, write) as s:
                    await s.initialize()
                    yield s
        else:
            raise ValueError(f"trasporto MCP non riconosciuto: {self.trasporto}")


class AzioneEmail(Server):
    """L'email della piattaforma: nel registro come un server, ma senza
    server. Ha le schede e il nome di un server; non ha una sessione."""

    def __init__(self, cfg: dict[str, Any]) -> None:
        cfg = {**cfg, "tools": cfg.get("tools") or {email.STRUMENTO: {}}}
        super().__init__(cfg)
        self.trasporto = "piattaforma"
        self.chi_risponde = cfg.get("chi_risponde", "") or "il modulo per scrivere"
        self.destinatario: str = str(cfg.get("destinatario", "")).strip()
        self.oggetto_prefisso: str = str(cfg.get("oggetto_prefisso", "")).strip()
        self.informativa: str = str(cfg.get("informativa", "")).strip()
        self.campi = campi_azione.schema(cfg.get("campi"))

    @asynccontextmanager
    async def sessione(self, attesa: float | None = None):
        raise RuntimeError(f"{self.nome} e' un'azione della piattaforma: non ha un server")
        yield  # pragma: no cover

    def schema_per_il_modello(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": f"{self.nome}{SEP}{email.STRUMENTO}",
                "description": email.descrizione(self.cfg),
                "parameters": email.parametri(self.cfg),
            },
        }


class Registro:
    def __init__(
        self, percorso: Path, parole_vuote: frozenset[str] = frozenset()
    ) -> None:
        self.percorso = percorso
        # Le parole che non dicono di cosa parla una domanda. Le dichiara il
        # pack per la ricerca nella wiki, e qui servono alla stessa cosa:
        # scegliere i termini con cui filtrare un risultato.
        self.parole_vuote = parole_vuote
        self.servers: dict[str, Server] = {}
        self.errori: dict[str, str] = {}
        self.negati: dict[str, str] = {}
        self.verificato: float = 0.0
        self._schemi: list[dict[str, Any]] = []
        self._chi: dict[str, tuple[str, str]] = {}

    # ---------- dichiarazione ----------

    def carica(self) -> None:
        if not self.percorso.exists():
            log.warning("nessun registro MCP in %s: il bot risponde dalla sola wiki", self.percorso)
            return
        raw = json.loads(self.percorso.read_text(encoding="utf-8"))
        for voce in raw.get("servers", []):
            if not voce.get("enabled", True):
                continue
            server = AzioneEmail(voce) if email.e_email(voce) else Server(voce)
            if server.nome in self.servers:
                log.error("due server MCP si chiamano '%s': il secondo e' ignorato", server.nome)
                continue
            self.servers[server.nome] = server

    # ---------- strumenti ----------

    async def leggi_strumenti(self) -> None:
        """Elenca gli strumenti di ogni server. All'avvio, non a ogni turno."""
        schemi: list[dict[str, Any]] = []
        self._chi.clear()
        self.errori.clear()
        self.negati.clear()

        for nome, server in self.servers.items():
            if isinstance(server, AzioneEmail):
                qualificato = f"{nome}{SEP}{email.STRUMENTO}"
                if server.scheda(email.STRUMENTO).ammesso:
                    self._chi[qualificato] = (nome, email.STRUMENTO)
                    schemi.append(server.schema_per_il_modello())
                else:
                    self.negati[qualificato] = server.scheda(email.STRUMENTO).negato
                log.info("azione '%s': email a %s", nome, server.destinatario or "(nessuno)")
                continue
            try:
                async with server.sessione() as s:
                    esito = await s.list_tools()
            except Exception as exc:  # un server giu' non deve azzerare l'agente
                self.errori[nome] = _senza_segreti(
                    f"{type(exc).__name__}: {exc}", server.cfg
                )
                log.warning("server MCP '%s' non raggiungibile: %s", nome, exc)
                continue

            for tool in esito.tools:
                qualificato = f"{nome}{SEP}{tool.name}"
                scheda = server.scheda(tool.name)
                if not scheda.ammesso:
                    self.negati[qualificato] = scheda.negato
                    continue
                if qualificato in self._chi:
                    log.error("nome qualificato ripetuto: %s", qualificato)
                    continue
                self._chi[qualificato] = (nome, tool.name)
                schemi.append(
                    {
                        "type": "function",
                        "function": {
                            "name": qualificato,
                            "description": tool.description or "",
                            "parameters": self._parametri(tool, scheda),
                        },
                    }
                )
            log.info(
                "server MCP '%s' (%s): %d strumenti, %d negati",
                nome, server.trasporto,
                sum(1 for q in self._chi if q.startswith(f"{nome}{SEP}")),
                sum(1 for q in self.negati if q.startswith(f"{nome}{SEP}")),
            )

        self._schemi = schemi
        self.verificato = time.time()

    @staticmethod
    def _parametri(tool: Any, scheda: Scheda) -> dict[str, Any]:
        """Lo schema degli argomenti, meno quelli che dichiara il pack.

        `disease` vale sempre «glioblastoma» in questa installazione: non e'
        una scelta del modello, e chiedergliela sarebbe un'occasione di
        sbagliarla. Resta suo cio' che dipende davvero dalla domanda.
        """
        # L'SDK ha rinominato il campo fra la 1.x e la 2.x: si accettano
        # entrambi, perche' un aggiornamento di libreria non deve togliere gli
        # strumenti al bot senza dirlo.
        grezzo = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
        schema = dict(grezzo or {"type": "object", "properties": {}})
        if not scheda.argomenti_fissi:
            return schema
        proprieta = {
            k: v for k, v in (schema.get("properties") or {}).items()
            if k not in scheda.argomenti_fissi
        }
        schema["properties"] = proprieta
        schema["required"] = [
            r for r in (schema.get("required") or []) if r not in scheda.argomenti_fissi
        ]
        return schema

    def schemi_per(self, ammessi: list[str] | None) -> list[dict[str, Any]]:
        """Gli schemi che un'installazione vede.

        `None` significa «tutti quelli non negati». Uno strumento che
        un'installazione non vede non arriva negli schemi: non puo' essere
        chiamato perche' il modello non sa che esiste.
        """
        if ammessi is None:
            return list(self._schemi)
        consentiti = set(ammessi)
        return [s for s in self._schemi if s["function"]["name"] in consentiti]

    def schemi_visibili(self, ammessi: list[str] | None) -> list[str]:
        return [s["function"]["name"] for s in self.schemi_per(ammessi)]

    def esclusi_per(self, ammessi: list[str] | None) -> dict[str, str]:
        """Cosa un'installazione non vede, e perche'.

        Due motivi diversi, perche' contano in modo diverso: negato dal
        registro — con la ragione scritta nel file — oppure non elencato fra
        quelli che questa installazione abilita.
        """
        fuori = dict(self.negati)
        if ammessi is not None:
            consentiti = set(ammessi)
            for qualificato in self._chi:
                if qualificato not in consentiti:
                    fuori[qualificato] = "non elencato per questa installazione"
        return dict(sorted(fuori.items()))

    def etichetta_di(self, qualificato: str) -> str:
        server, tool = self._chi.get(qualificato, ("", ""))
        if not server:
            return qualificato
        return self.servers[server].scheda(tool).etichetta or qualificato

    def scheda_di(self, qualificato: str) -> Scheda:
        server, tool = self._chi.get(qualificato, ("", ""))
        return self.servers[server].scheda(tool) if server else Scheda()

    def azione_di(self, qualificato: str) -> "AzioneEmail | None":
        """L'azione della piattaforma dietro un nome qualificato, se lo e'."""
        server, _ = self._chi.get(qualificato, ("", ""))
        trovato = self.servers.get(server) if server else None
        return trovato if isinstance(trovato, AzioneEmail) else None

    def chi_risponde_di(self, qualificato: str) -> str:
        server, _ = self._chi.get(qualificato, ("", ""))
        return self.servers[server].chi_risponde if server else "lo strumento"

    @property
    def conosciuti(self) -> int:
        return len(self._chi)

    def conosce(self, qualificato: str) -> bool:
        return qualificato in self._chi

    # ---------- chiamata ----------

    async def chiama(
        self, qualificato: str, argomenti: dict[str, Any], domanda: str = ""
    ) -> Ridotto:
        nome_server, tool = self._chi[qualificato]
        server = self.servers[nome_server]
        if isinstance(server, AzioneEmail):
            # Un'azione non si chiama: si propone, e la conferma la persona.
            raise RuntimeError(f"{qualificato} e' un'azione: si conferma, non si chiama")
        scheda = server.scheda(tool)
        tutti = {**argomenti, **scheda.argomenti_fissi}

        inizio = time.monotonic()
        async with server.sessione() as s:
            esito = await s.call_tool(tool, tutti)
        durata = time.monotonic() - inizio

        pezzi = []
        for item in esito.content:
            testo = getattr(item, "text", None)
            pezzi.append(testo if testo is not None else str(item))
        grezzo = "\n".join(pezzi)

        ridotto = riduci(
            grezzo, scheda.riduzione, tutti, domanda, self.parole_vuote
        )
        log.info(
            "strumento %s in %.1fs: %d caratteri -> %d",
            qualificato, durata, len(grezzo), len(ridotto.testo),
        )
        return ridotto

    async def scalda(self) -> None:
        """Una chiamata per strumento ammesso, all'avvio.

        I centri specializzati hanno preso cinquantatre secondi alla prima
        chiamata e un decimo di secondo alla seconda: il server tiene un
        risultato caldo, e quei cinquantatre secondi sono il costo di una
        cache fredda. Pagarlo qui significa che non lo paga nessuno che scrive.
        """
        async def una(qualificato: str) -> None:
            nome_server, tool = self._chi[qualificato]
            scheda = self.servers[nome_server].scheda(tool)
            if not scheda.argomenti_fissi:
                return  # senza argomenti dichiarati non si sa cosa scaldare
            try:
                await self.chiama(qualificato, {})
            except Exception as exc:
                log.warning("scaldata di %s non riuscita: %s", qualificato, exc)

        await asyncio.gather(*(una(q) for q in list(self._chi)), return_exceptions=True)

    # ---------- diagnostica ----------

    def salute(self) -> dict[str, Any]:
        return {
            "server": [
                {
                    "nome": nome,
                    "trasporto": server.trasporto,
                    "raggiungibile": nome not in self.errori,
                    "strumenti": sorted(
                        q for q in self._chi if q.startswith(f"{nome}{SEP}")
                    ),
                    "errore": self.errori.get(nome),
                }
                for nome, server in sorted(self.servers.items())
            ],
            "negati": dict(sorted(self.negati.items())),
            "verificato": self.verificato,
        }
