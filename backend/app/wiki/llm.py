"""Chiamata sincrona al modello, riusando il client della Fase 1.

Il client e' asincrono e in streaming perche' serve al widget; qui serve una
chiamata secca. Si riusa lo stesso codice invece di scriverne un altro: e'
quello che gia' sa riconoscere il pensiero dei modelli di ragionamento e non
scambiarlo per una risposta.
"""
from __future__ import annotations

import asyncio

from ..config import RIPROVA, settings_wiki
from ..llm.client import LLMClient, dal_profilo


async def _completa(client: LLMClient, sistema: str, utente: str) -> str:
    testo = ""
    async for evento in client.stream(
        [{"role": "system", "content": sistema}, {"role": "user", "content": utente}],
        compito="wiki",
    ):
        if evento["type"] == "token":
            testo += evento["text"]
    await client.aclose()
    return testo.strip()


def completa(sistema: str, utente: str, temperature: float = 0.2,
             max_tokens: int | None = None) -> str:
    config = settings_wiki()
    client = dal_profilo(config, temperature=temperature, max_tokens=max_tokens,
                         **RIPROVA["lavori"])
    return asyncio.run(_completa(client, sistema, utente))
