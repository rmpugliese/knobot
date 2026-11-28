"""Le statistiche d'uso, dalle righe del registro.

Si calcolano a ogni apertura della pagina: il registro dura al massimo
qualche mese, e qualche migliaio di righe si contano in un attimo. Funzioni
pure, senza I/O, cosi' i conti si provano su un registro finto.

Ogni numero che corrisponde a dei turni si legge con lo stesso `turni` della
pagina Conversazioni: il link che porta li' mostra esattamente quei turni.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from .conversazioni import turni as turni_del_registro


def percentile(valori: list[float], p: float) -> float:
    """Il p-esimo percentile, a rango piu' vicino: un valore che c'e' davvero."""
    if not valori:
        return 0.0
    ordinati = sorted(valori)
    return ordinati[max(0, math.ceil(p / 100 * len(ordinati)) - 1)]


@dataclass
class Gruppo:
    """I conti di un giorno o di un'installazione."""
    nome: str
    sessioni: set[str] = field(default_factory=set)
    turni: int = 0
    ripieghi: int = 0
    errori: int = 0
    quote: int = 0

    @property
    def conversazioni(self) -> int:
        return len(self.sessioni)


@dataclass
class Passo:
    nome: str
    turni: int
    mediana: float


def calcola(righe: list[dict[str, Any]]) -> dict[str, Any]:
    turni = turni_del_registro(righe)
    giorni: dict[str, Gruppo] = {}
    installazioni: dict[str, Gruppo] = {}

    def gruppi(riga: dict[str, Any]) -> tuple[Gruppo, Gruppo]:
        giorno = str(riga.get("quando", ""))[:10] or "?"
        nome = str(riga.get("installazione", "")) or "?"
        return (giorni.setdefault(giorno, Gruppo(giorno)),
                installazioni.setdefault(nome, Gruppo(nome)))

    for t in turni:
        for g in gruppi(t):
            g.turni += 1
            if t.get("sessione"):
                g.sessioni.add(str(t["sessione"]))
            g.ripieghi += t.get("esito") == "ripiego"
            g.errori += t.get("esito") == "errore"
    quote = [r for r in righe if r.get("tipo") == "quota"]
    for r in quote:
        for g in gruppi(r):
            g.quote += 1

    risposte = [t for t in turni if t.get("esito") == "risposta"]
    secondi = [float(t["secondi"]) for t in turni if t.get("esito") != "errore" and t.get("secondi")]
    per_passo: dict[str, list[float]] = {}
    for t in turni:
        for nome, s in (t.get("tempi") or {}).items():
            try:
                per_passo.setdefault(str(nome), []).append(float(s))
            except (TypeError, ValueError):
                continue
    strumenti = Counter(str(s) for t in turni for s in (t.get("strumenti") or []))

    return {
        "turni": len(turni),
        "conversazioni": len({t.get("sessione") for t in turni if t.get("sessione")}),
        "giorni": sorted(giorni.values(), key=lambda g: g.nome),
        "installazioni": sorted(installazioni.values(), key=lambda g: (-g.turni, g.nome)),
        "esiti": Counter(str(t.get("esito", "")) for t in turni),
        "con_citazioni": sum(1 for t in risposte if t.get("citazioni")),
        "risposte": len(risposte),
        "strumenti": strumenti.most_common(),
        "pollici": Counter(t.get("pollice") or "nessuno" for t in turni),
        "azioni": Counter(t["azione_esito"] for t in turni if t.get("azione_esito")),
        "tempo_mediano": round(median(secondi), 1) if secondi else 0.0,
        "tempo_90": round(percentile(secondi, 90), 1),
        "passi": sorted(
            (Passo(nome, len(v), round(median(v), 1)) for nome, v in per_passo.items()),
            key=lambda p: -p.mediana,
        ),
        "quote": len(quote),
    }
