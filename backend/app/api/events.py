"""Il contratto degli eventi SSE: un solo posto sa com'e' fatto il formato.

Tutto il progetto si appoggia a questi eventi, e il widget di un sito in
produzione puo' restare indietro rispetto al backend. Quindi:

- `meta` e' sempre il primo evento, anche quando segue subito un errore;
- un turno finisce con `done` oppure con `error`, mai entrambi, mai nessuno;
- i consumatori ignorano i tipi che non conoscono, cosi' aggiungerne uno non
  rompe i client gia' installati.
"""
from __future__ import annotations

import json
from typing import Any

from ..config import SSE_CONTRACT_VERSION

TERMINAL = ("done", "error")


def meta(session_id: str, turn_id: str) -> dict[str, Any]:
    return {
        "type": "meta",
        "v": SSE_CONTRACT_VERSION,
        "session_id": session_id,
        "turn_id": turn_id,
    }


def token(text: str) -> dict[str, Any]:
    return {"type": "token", "text": text}


def tool_start(tool: str, label: str) -> dict[str, Any]:
    return {"type": "tool_start", "tool": tool, "label": label}


def tool_end(tool: str, ok: bool = True) -> dict[str, Any]:
    return {"type": "tool_end", "tool": tool, "ok": ok}


def attesa(secondi: float) -> dict[str, Any]:
    """Il servizio del modello e' occupato e si riprova fra `secondi`: il
    widget lo dice sul passo in corso. Non porta lo stato: a chi aspetta
    basta sapere che si riprova."""
    return {"type": "attesa", "secondi": secondi}


def error(code: str, message: str) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message}


def done() -> dict[str, Any]:
    return {"type": "done"}


def encode(event: dict[str, Any]) -> str:
    """Serializza un evento come riga SSE."""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
