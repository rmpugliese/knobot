"""L'email a chi gestisce il chatbot: la dichiarazione.

Una voce di `mcp_servers.json` con `"tipo": "email"`:

    {
      "name": "posta",
      "tipo": "email",
      "destinatario": "info@esempio.it",
      "oggetto_prefisso": "[chatbot]",
      "informativa": "I dati servono solo a risponderti; li legge …",
      "campi": [{"nome": "telefono", "etichetta": "Telefono", "tipo": "telefono"}],
      "tools": {"scrivi": {"etichetta": "Preparo il messaggio", "quando": ["…"]}}
    }

Il modello la vede come `posta__scrivi`, come uno strumento qualunque, e la
sceglie leggendo i suoi `quando`. Il destinatario e' del pack: il modello non
lo vede e non lo puo' cambiare.
"""
from __future__ import annotations

import re
from typing import Any

from . import campi as C

TIPO = "email"
STRUMENTO = "scrivi"
INDIRIZZO = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[A-Za-z]{2,}$")


def e_email(voce: dict[str, Any]) -> bool:
    return voce.get("tipo") == TIPO


def problemi(voce: dict[str, Any]) -> list[str]:
    """Cosa non torna in una voce email del registro."""
    nome = voce.get("name", "?")
    fuori: list[str] = []
    if not INDIRIZZO.match(str(voce.get("destinatario", "")).strip()):
        fuori.append(f"email {nome}: il destinatario non è un indirizzo email")
    if not str(voce.get("informativa", "")).strip():
        fuori.append(f"email {nome}: manca l'informativa, il testo accanto al consenso")
    scheda = (voce.get("tools") or {}).get(STRUMENTO) or {}
    if not [q for q in scheda.get("quando", []) if str(q).strip()]:
        fuori.append(f"email {nome}: la scheda «{STRUMENTO}» non dice quando proporla")
    fuori += [f"email {nome}, {p}" for p in C.problemi(voce.get("campi"))]
    return fuori


def descrizione(voce: dict[str, Any]) -> str:
    """Come il modello vede lo strumento nella scelta."""
    return (
        "Prepara un messaggio per chi gestisce questo servizio: la persona lo "
        "controlla e lo manda lei. Non risponde alla domanda. Non sceglierlo "
        "per chi sta male o e' in pericolo adesso: a lui serve un soccorso, "
        "non una risposta via email."
    )


def parametri(voce: dict[str, Any]) -> dict[str, Any]:
    """Lo schema degli argomenti: solo i campi che il modello puo' proporre."""
    proprieta = {
        c.nome: {"type": "string", "description": c.etichetta}
        for c in C.schema(voce.get("campi")) if c.dal_modello
    }
    return {"type": "object", "properties": proprieta}
