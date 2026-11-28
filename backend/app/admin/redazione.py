"""Come si scrive la wiki: i testi che i prompt della distillazione leggono.

`redazione.opera` e' una frase in `pack.json`; gli altri sono file di prosa
del pack, dichiarati in `redazione.*` o nella `redazione` di una famiglia.
Si riscrivono solo i file che il pack dichiara: il cruscotto non sceglie
percorsi nuovi.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .il_pack import cambia
from .prompt import NonSalvato, _normalizza, _scrivi

CAMPI = {
    "entita": "Le entità: cosa diventa una pagina di entità e come si chiama.",
    "concetti": "I concetti: quali argomenti meritano una pagina loro.",
    "non_sono_pagine": "Cosa non diventa una pagina, anche se la sorgente ne parla.",
    "consolidamento": "Come si uniscono due pagine che parlano della stessa cosa.",
    "regole": "Regole di redazione del dominio, in coda a quelle del motore.",
}


@dataclass(frozen=True)
class Testo:
    file: str        # il percorso nel pack, come lo dichiara pack.json
    spiega: str
    testo: str


def _raw(pack: Path) -> dict[str, Any]:
    return json.loads((pack / "pack.json").read_text(encoding="utf-8"))


def _dichiarati(pack: Path) -> dict[str, str]:
    """file -> a cosa serve, in ordine: prima i campi di redazione, poi le famiglie."""
    raw = _raw(pack)
    fuori: dict[str, str] = {}
    for chiave, spiega in CAMPI.items():
        file = (raw.get("redazione") or {}).get(chiave)
        if isinstance(file, str) and file.strip():
            fuori.setdefault(file.strip(), spiega)
    per_file: dict[str, list[str]] = {}
    for nome, famiglia in (raw.get("families") or {}).items():
        file = (famiglia or {}).get("redazione")
        if isinstance(file, str) and file.strip():
            per_file.setdefault(file.strip(), []).append(nome)
    for file, famiglie in per_file.items():
        fuori.setdefault(file, "Come si scrive una pagina " + (
            "della famiglia " if len(famiglie) == 1 else "delle famiglie ") + ", ".join(famiglie) + ".")
    return fuori


def _dentro(pack: Path, file: str) -> Path:
    percorso = (pack / file).resolve()
    if not percorso.is_relative_to(pack.resolve()):
        raise KeyError(file)
    return percorso


def leggi(pack: Path) -> dict[str, Any]:
    testi = []
    for file, spiega in _dichiarati(pack).items():
        percorso = _dentro(pack, file)
        testi.append(Testo(file, spiega, percorso.read_text(encoding="utf-8") if percorso.is_file() else ""))
    return {"opera": str((_raw(pack).get("redazione") or {}).get("opera", "")), "testi": testi}


def salva(pack: Path, campi: dict[str, str]) -> None:
    """`opera`, e `file:<percorso>` per ogni file dichiarato. Un file che il
    pack non dichiara e' rifiutato."""
    dichiarati = _dichiarati(pack)
    nuovi: dict[Path, str] = {}
    for chiave, valore in campi.items():
        if not chiave.startswith("file:"):
            continue
        file = chiave.removeprefix("file:")
        if file not in dichiarati:
            raise NonSalvato([f"«{file}» non è un file di redazione di questo pack"])
        nuovi[_dentro(pack, file)] = _normalizza(valore).strip() + "\n"
    opera = " ".join(campi.get("opera", "").split())
    if "opera" in campi:
        def applica(raw: dict[str, Any]) -> None:
            redazione = raw.setdefault("redazione", {})
            if opera:
                redazione["opera"] = opera
            else:
                redazione.pop("opera", None)
        cambia(pack, applica)
    for percorso, testo in nuovi.items():
        _scrivi(percorso, testo)
