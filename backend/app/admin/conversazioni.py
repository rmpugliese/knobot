"""Le conversazioni del registro, per il cruscotto.

Il registro (Fase 9) scrive una riga per turno e una per ogni pollice, in
file diversi se il pollice arriva il giorno dopo. Qui si rimettono insieme:
ogni turno con il suo pollice, l'ultimo dato.
"""
from __future__ import annotations

from typing import Any

ESITI = ("risposta", "ripiego", "modulo", "errore")
POLLICI = ("su", "giu", "nessuno")
MASSIMO = 200


def turni(righe: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """I turni, i piu' recenti per primi, ciascuno con `pollice` e `secondi`."""
    pollici: dict[str, str] = {}
    azioni: dict[str, str] = {}
    for r in righe:
        if r.get("tipo") == "feedback" and r.get("turno"):
            pollici[r["turno"]] = r.get("valore", "")
        elif r.get("tipo") == "azione" and r.get("turno"):
            azioni[r["turno"]] = r.get("esito", "")
    fuori = []
    for r in righe:
        if r.get("tipo") != "turno":
            continue
        t = dict(r)
        t["pollice"] = pollici.get(r.get("turno", ""), "")
        if r.get("azione"):
            t["azione_esito"] = azioni.get(r.get("turno", ""), "non mandata")
        t["secondi"] = round(sum(float(s) for s in (r.get("tempi") or {}).values()), 1)
        fuori.append(t)
    fuori.sort(key=lambda t: str(t.get("quando", "")), reverse=True)
    return fuori


def filtra(
    elenco: list[dict[str, Any]], esito: str = "", pollice: str = "", testo: str = "",
    installazione: str = "", strumento: str = "",
) -> list[dict[str, Any]]:
    """I turni che passano tutti i filtri dati; un filtro vuoto non filtra."""
    cercato = testo.strip().casefold()

    def passa(t: dict[str, Any]) -> bool:
        if esito and t.get("esito") != esito:
            return False
        if installazione and (str(t.get("installazione", "")) or "?") != installazione:
            return False
        if strumento and strumento not in (t.get("strumenti") or []):
            return False
        if pollice == "nessuno" and t.get("pollice"):
            return False
        if pollice in ("su", "giu") and t.get("pollice") != pollice:
            return False
        if cercato and cercato not in (
            f"{t.get('domanda', '')}\n{t.get('risposta', '')}".casefold()
        ):
            return False
        return True

    return [t for t in elenco if passa(t)]


def sessione(elenco: list[dict[str, Any]], id: str) -> list[dict[str, Any]]:
    """I turni di una sessione, nell'ordine in cui sono avvenuti."""
    return sorted(
        (t for t in elenco if t.get("sessione") == id),
        key=lambda t: str(t.get("quando", "")),
    )
