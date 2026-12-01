"""Applicazione FastAPI."""
from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from .agent.loop import Agent
from .archivio import nome_pack
from .agent.recupero import Recupero
from .mcpclient.registry import Registro
from .api.routes import router
from .api.security import RateLimiter
from .admin.pagine import monta as monta_cruscotto
from .admin import prima_configurazione
from .config import RIPROVA, ignorate_dal_profilo, prepara_cartella_dati, settings
from .registro.scrittore import Registro as RegistroConversazioni
from .installations import InstallationRegistry
from .llm.client import LLMClient, contesto_caricato, dal_profilo
from .sources.config import SourcesConfig
from .sources.store import SourceStore
from .wiki.config import WikiConfig
from .wiki.indice import costruisci


class JsonInUtf8:
    """Dichiara `charset=utf-8` nelle risposte JSON. Senza, alcuni browser
    leggono «è» come «Ã¨» quando si apre `/health` a mano. Sta fuori da
    tutto, cosi' vale anche per le risposte dei middleware."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def manda(messaggio):
            if messaggio["type"] == "http.response.start":
                messaggio["headers"] = [
                    (k, b"application/json; charset=utf-8")
                    if k.lower() == b"content-type" and v == b"application/json" else (k, v)
                    for k, v in messaggio.get("headers", [])
                ]
            await send(messaggio)

        await self.app(scope, receive, manda)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("knobot")


class OriginiDelleInstallazioni(CORSMiddleware):
    """CORS con le origini lette a ogni richiesta, dal registro in memoria.

    Le installazioni si cambiano dal cruscotto: un'origine nuova deve valere
    subito, e una tolta smettere subito, senza riavviare.
    """

    def __init__(self, app, origini, **opzioni) -> None:
        super().__init__(app, allow_origins=(), **opzioni)
        self._origini = origini

    def is_allowed_origin(self, origin: str) -> bool:
        return origin in self._origini()


def create_app() -> FastAPI:
    # Al primo avvio la cartella dati e' vuota: le sue cartelle, e i profili.
    prepara_cartella_dati()
    config = settings()

    registry = InstallationRegistry(config.installations_path)
    registry.load()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if prima_configurazione.serve(config):
            # Una cartella dati senza configurazione: non c'e' ancora un pack
            # da caricare. Solo la pagina della prima configurazione, e un
            # codice d'accesso nel log.
            prima_configurazione.avvia(app)
            yield
            return
        llm = dal_profilo(config, **RIPROVA["chatbot"])
        app.state.llm = llm

        # L'indice si carica una volta: la wiki cambia quando gira un ingest,
        # cioe' fuori dal servizio. `POST /reload` lo rilegge senza riavviare.
        # Il pack: quale chatbot serve questo processo. Senza, ci si ferma
        # qui, con un messaggio che dice cosa manca.
        app.state.pack = config.pack_path
        log.info("pack: %s", app.state.pack)
        app.state.wiki_config = WikiConfig.load()
        app.state.registro = RegistroConversazioni(config.log_path, nome_pack(app.state.pack), config.log_giorni)
        app.state.registro.pulisci()
        sources_config = SourcesConfig.load()
        app.state.sources = SourceStore(sources_config.output_dir)
        app.state.indice = costruisci(app.state.wiki_config)
        recupero = Recupero(
            app.state.indice, app.state.wiki_config, app.state.sources,
            sources_config.site,
        )
        app.state.recupero = recupero
        app.state.site = sources_config.site

        # Il registro degli strumenti: dichiarato in un file, letto una volta
        # all'avvio. Un server irraggiungibile e' un avviso, non un errore —
        # il bot risponde dalla sola wiki.
        mcp = Registro(config.mcp_servers_path, app.state.wiki_config.parole_vuote)
        mcp.carica()
        await mcp.leggi_strumenti()
        app.state.mcp = mcp
        app.state.agent = Agent(llm, recupero, mcp=mcp, wiki=app.state.wiki_config)
        log.info(
            "wiki: %d pagine, %d sezioni, %d racconti",
            len(app.state.indice.pagine),
            len(app.state.indice.argomenti),
            len(app.state.indice.separate),
        )
        log.info(
            "modello: %s su %s%s",
            config.llm_model or "(quello caricato)",
            config.llm_base_url,
            f" (profilo {config.modello})" if config.modello else "",
        )
        for riga in ignorate_dal_profilo(config):
            log.warning("%s", riga)
        finestra = await contesto_caricato(config.llm_base_url, config.llm_model)
        if finestra:
            servono = config.contesto_minimo
            log.info("contesto caricato: %s token", f"{finestra:,}")
            if finestra < servono:
                # Sforandolo non arriva un errore che lo dica, ma una risposta
                # malformata: il difetto si presenta come «il modello ogni
                # tanto sbaglia», ed e' gia' costato due volte.
                log.error(
                    "CONTESTO TROPPO PICCOLO: %s token caricati, ne servono "
                    "almeno %s. Ricarica il modello in LM Studio con una "
                    "finestra piu' grande, o le risposte lunghe falliranno in "
                    "modo poco leggibile.",
                    f"{finestra:,}", f"{servono:,}",
                )
        app.state.contesto_caricato = finestra
        log.info(
            "installazioni attive: %d da %s",
            len(registry.active),
            config.installations_path,
        )
        if not registry.active:
            log.warning(
                "nessuna installazione attiva: creane una con "
                "scripts/new_installation.py e salvala in %s",
                config.installations_path,
            )
        # La scaldata non blocca la partenza: si lancia e si dimentica.
        # Cinquantatre secondi di cache fredda li paga il servizio, non chi
        # scrive; se falliscono, il primo turno li paghera' e basta.
        if config.mcp_scalda and mcp.servers:
            asyncio.create_task(mcp.scalda())
        yield
        await llm.aclose()

    app = FastAPI(title="knobot", version="0.1.0", lifespan=lifespan)
    app.state.installations = registry
    app.state.rate_limiter = RateLimiter()

    app.add_middleware(
        OriginiDelleInstallazioni,
        origini=lambda: app.state.installations.all_origins(),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Installation-Token"],
    )

    @app.get("/widget/knobot.js", include_in_schema=False)
    async def widget_js():
        """Il widget compilato: un sito lo include con un solo <script>.
        `no-cache` fa ricontrollare il file a ogni pagina, cosi' un widget
        nuovo arriva senza aspettare che scada la cache dei visitatori."""
        file = settings().widget_path
        if not file.is_file():
            return PlainTextResponse(
                "Il widget non e' compilato: npm --prefix widget run build",
                status_code=404,
            )
        return FileResponse(
            file, media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    app.include_router(router)
    monta_cruscotto(app)
    prima_configurazione.monta(app)
    app.add_middleware(JsonInUtf8)
    return app


app = create_app()
