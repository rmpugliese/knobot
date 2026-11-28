"""Le richieste degli interessati: trovare, esportare e cancellare le
conversazioni di una persona.

Il registro non sa chi ha scritto: nessun identificativo, i contatti tolti
prima di arrivare su disco. Si cerca allora come la persona puo' dire: cosa
ha scritto, e quando. Le sessioni trovate si guardano e si scelgono a mano,
una per una.

**Cancellare** toglie le sessioni scelte dai file del registro e dalle
valutazioni, riscrivendo ogni file in modo atomico: le altre righe degli
stessi giorni restano uguali. Resta traccia **che** si e' cancellato, non
**cosa**: data, quante sessioni e turni, e il motivo, in
`cancellazioni.jsonl`. Nessun testo e nessun codice di sessione.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..registro.scrittore import _GIORNO
from ..registro.valutazione import Valutazioni

CANCELLAZIONI = "cancellazioni.jsonl"
MASSIMO = 100


def cerca(righe: list[dict[str, Any]], testo: str = "", dal: str = "", al: str = "") -> list[dict[str, Any]]:
    """Le sessioni con almeno una domanda che contiene `testo`, fra le date
    `dal` e `al` comprese (AAAA-MM-GG; vuote: nessun limite)."""
    cercato = " ".join(testo.split()).casefold()
    trovate: set[str] = set()
    per_sessione: dict[str, list[dict[str, Any]]] = {}
    for r in righe:
        if r.get("tipo") != "turno" or not r.get("sessione"):
            continue
        per_sessione.setdefault(str(r["sessione"]), []).append(r)
        giorno = str(r.get("quando", ""))[:10]
        if (dal and giorno < dal) or (al and giorno > al):
            continue
        if cercato and cercato not in " ".join(str(r.get("domanda", "")).split()).casefold():
            continue
        trovate.add(str(r["sessione"]))
    fuori = []
    for s in trovate:
        turni = sorted(per_sessione[s], key=lambda t: str(t.get("quando", "")))
        fuori.append({
            "sessione": s, "turni": len(turni), "installazione": turni[0].get("installazione", ""),
            "dal": str(turni[0].get("quando", ""))[:16].replace("T", " "),
            "al": str(turni[-1].get("quando", ""))[:16].replace("T", " "),
            "domande": [str(t.get("domanda", "")) for t in turni],
        })
    fuori.sort(key=lambda s: s["dal"], reverse=True)
    return fuori


def _delle_sessioni(righe: list[dict[str, Any]], sessioni: set[str]) -> tuple[list[dict], set[str]]:
    """Le righe che appartengono alle sessioni: i turni, e pollici e moduli
    legati a quei turni (non portano la sessione)."""
    turni = {str(r.get("turno")) for r in righe
             if r.get("tipo") == "turno" and str(r.get("sessione", "")) in sessioni and r.get("turno")}
    loro = [r for r in righe if (r.get("tipo") == "turno" and str(r.get("sessione", "")) in sessioni)
            or (r.get("tipo") in ("feedback", "azione") and str(r.get("turno", "")) in turni)]
    return loro, turni


def esporta(righe: list[dict[str, Any]], valutazioni: Valutazioni, sessioni: set[str]) -> dict[str, Any]:
    """Cio' che il registro tiene di queste sessioni, in un documento solo."""
    loro, turni = _delle_sessioni(righe, sessioni)
    giudizi = [v for v in valutazioni.tutte() if str(v.get("turno")) in turni]
    fuori = []
    for s in sorted(sessioni):
        dei_turni = sorted((r for r in loro if r.get("tipo") == "turno" and r.get("sessione") == s),
                           key=lambda r: str(r.get("quando", "")))
        ids = {r.get("turno") for r in dei_turni}
        fuori.append({
            "sessione": s,
            "turni": dei_turni,
            "pollici_e_moduli": [r for r in loro if r.get("tipo") != "turno" and r.get("turno") in ids],
            "valutazioni": [v for v in giudizi if v.get("turno") in ids],
        })
    return {
        "esportato": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "nota": "Le conversazioni come il registro le conserva: email, telefoni e codici fiscali "
                "erano gia' stati tolti prima della scrittura.",
        "sessioni": fuori,
    }


def _riscrivi(file: Path, tenere) -> int:
    """Riscrive un file JSONL con le sole righe da tenere, in modo atomico.
    Una riga che non si legge resta com'e': non e' nostra da cancellare."""
    righe = file.read_text(encoding="utf-8").splitlines()
    restano = []
    for testo in righe:
        try:
            riga = json.loads(testo)
        except json.JSONDecodeError:
            restano.append(testo)
            continue
        if tenere(riga):
            restano.append(testo)
    tolte = len(righe) - len(restano)
    if tolte:
        nuovo = file.with_name(file.name + ".tmp")
        fd = os.open(nuovo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(t + "\n" for t in restano))
        os.replace(nuovo, file)
    return tolte


def cancella(cartella: Path, sessioni: set[str], motivo: str) -> dict[str, int]:
    """Toglie le sessioni dal registro e dalle valutazioni. `motivo` e'
    obbligatorio: e' la sola cosa, oltre ai conti, che resta."""
    motivo = " ".join(motivo.split())
    if not motivo:
        raise ValueError("Scrivi il motivo: per esempio «richiesta del 26 novembre via email».")
    if not sessioni:
        raise ValueError("Nessuna sessione scelta.")
    file_giorni = sorted(f for f in cartella.iterdir() if _GIORNO.match(f.name)) if cartella.is_dir() else []
    turni: set[str] = set()
    for f in file_giorni:
        for testo in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(testo)
            except json.JSONDecodeError:
                continue
            if r.get("tipo") == "turno" and str(r.get("sessione", "")) in sessioni and r.get("turno"):
                turni.add(str(r["turno"]))

    def tenere(r: dict[str, Any]) -> bool:
        if r.get("tipo") == "turno":
            return str(r.get("sessione", "")) not in sessioni
        if r.get("tipo") in ("feedback", "azione"):
            return str(r.get("turno", "")) not in turni
        return True

    for f in file_giorni:
        _riscrivi(f, tenere)
    Valutazioni(cartella).riscrivi(
        lambda v: str(v.get("turno", "")) not in turni and str(v.get("sessione", "")) not in sessioni)
    conti = {"sessioni": len(sessioni), "turni": len(turni)}
    fd = os.open(cartella / CANCELLAZIONI, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "quando": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            **conti, "motivo": motivo[:300],
        }, ensure_ascii=False) + "\n")
    return conti


def storico(cartella: Path) -> list[dict[str, Any]]:
    file = cartella / CANCELLAZIONI
    if not file.is_file():
        return []
    fuori = []
    for testo in file.read_text(encoding="utf-8").splitlines():
        try:
            fuori.append(json.loads(testo))
        except json.JSONDecodeError:
            continue
    return list(reversed(fuori))
