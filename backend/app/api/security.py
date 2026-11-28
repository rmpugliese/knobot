"""Riconoscimento dell'installazione, vincolo alle origini, quota.

Tre controlli distinti, con tre effetti distinti:

- il **token** dice quale installazione sta parlando. Non e' un segreto: sta
  nel sorgente di una pagina pubblica. Identifica e permette di revocare;
- l'**origine** lega il token a un sito. L'intestazione la mette il browser e
  il JavaScript della pagina non puo' falsificarla, quindi ferma chi copia lo
  snippet altrove. Non ferma uno script fuori dal browser;
- la **quota** e' l'unica difesa vera dall'abuso, perche' non dipende da niente
  che il client possa dichiarare.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from ..installations import Installation, InstallationRegistry

TOKEN_HEADER = "X-Installation-Token"


def _refuse(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


class RateLimiter:
    """Finestra scorrevole di un minuto, tenuta in memoria.

    Vale per un solo processo: con piu' worker ogni worker ha il suo contatore
    e la quota effettiva si moltiplica per il numero di worker. E' una rete di
    sicurezza dell'applicazione, non il limite di produzione, che in Fase 14
    fara' il reverse proxy.
    """

    WINDOW_S = 60.0

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit_per_minute: int) -> float | None:
        """Registra una richiesta. Restituisce i secondi di attesa se la quota
        e' esaurita, altrimenti None."""
        if limit_per_minute <= 0:
            return None

        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] >= self.WINDOW_S:
            hits.popleft()

        if len(hits) >= limit_per_minute:
            return max(1.0, self.WINDOW_S - (now - hits[0]))

        hits.append(now)
        return None


def stessa_origine(request: Request, origin: str) -> bool:
    """Vero se la pagina che chiama e' servita dal backend stesso.

    Le pagine di questa origine le scrive il backend (la prova del widget nel
    cruscotto): nessun sito altrui ci puo' mettere uno script. Dietro un
    proxy l'indirizzo pubblico puo' non coincidere, e allora vale il
    controllo normale.
    """
    propria = f"{request.url.scheme}://{request.url.netloc}"
    return origin.rstrip("/").lower() == propria.lower()


def resolve_installation(request: Request) -> Installation:
    """Dipendenza FastAPI: riconosce l'installazione o rifiuta la richiesta."""
    registry: InstallationRegistry = request.app.state.installations
    limiter: RateLimiter = request.app.state.rate_limiter

    token = request.headers.get(TOKEN_HEADER)
    if not token:
        raise _refuse(401, "token_missing", f"Intestazione {TOKEN_HEADER} assente.")

    installation = registry.find(token)
    if installation is None:
        # Stesso messaggio per token sconosciuto e disabilitato sarebbe piu'
        # prudente in un contesto autenticato; qui il token non e' un segreto e
        # un messaggio preciso fa risparmiare tempo a chi installa.
        raise _refuse(401, "token_unknown", "Token non riconosciuto.")

    if not installation.enabled:
        raise _refuse(401, "token_disabled", "Questa installazione e' disattivata.")

    origin = request.headers.get("origin")
    if origin and not stessa_origine(request, origin) and not installation.allows(origin):
        # Origine assente: la richiesta non parte da una pagina (curl, un
        # server, un test). Il vincolo serve a legare il token a un sito, e i
        # browser l'origine la mandano sempre su una POST cross-origin.
        raise _refuse(
            403,
            "origin_not_allowed",
            f"L'origine {origin} non e' fra quelle dichiarate per questa installazione.",
        )

    retry_after = limiter.check(installation.token, installation.rate_limit_per_minute)
    if retry_after is not None:
        # Le quote superate si contano nel cruscotto (Fase 10c): una quota
        # troppo stretta respinge persone vere, e senza la riga non si vede.
        registro = getattr(request.app.state, "registro", None)
        if registro is not None:
            registro.quota(installation.name)
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": "Troppe richieste. Riprova fra poco.",
            },
            headers={"Retry-After": str(int(retry_after))},
        )

    return installation
