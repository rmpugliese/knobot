"""I documenti PDF di un pack, e le sorgenti che ne nascono.

Un PDF caricato resta nel pack, in `documenti/`, e le sue informazioni in
`documenti.json`: titolo, natura, l'indirizzo dove sta online se c'e', la
nota sui diritti, quando e' stato caricato e un'impronta del contenuto. Si
versiona con il pack, come le sorgenti.

Ogni capitolo diventa una sorgente in `wiki/sources`, accanto agli articoli,
con `tipo: documento`: la distillazione la legge senza un percorso a parte.
L'indirizzo citato porta alla prima pagina del capitolo, `file.pdf#page=N`:
quello del PDF online se c'e', altrimenti quello che serve il backend.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import SourcesConfig
from .convert import word_count
from .pdf import CARATTERI_MAX, PdfIllegibile, capitoli, leggi
from .store import Source, SourceStore

CARTELLA = "documenti"
FILE = "documenti.json"
TIPO = "documento"
PERCORSO = "/documenti/"          # dove il backend li serve
DIMENSIONE_MAX = 50 * 1024 * 1024
# Gli id di WordPress sono piccoli: questi stanno in un intervallo loro.
BASE_ID = 10 ** 12


class NonImportabile(ValueError):
    """Un PDF che si apre ma non si puo' importare: scansionato, vuoto, o
    senza un indirizzo da citare."""


@dataclass(frozen=True)
class Esito:
    file: str
    titolo: str
    pagine: int
    capitoli: int
    invariato: bool


# ---------- l'elenco ----------

def _elenco_file(pack: Path) -> Path:
    return pack / FILE


def elenco(pack: Path) -> list[dict[str, Any]]:
    file = _elenco_file(pack)
    if not file.is_file():
        return []
    raw = json.loads(file.read_text(encoding="utf-8"))
    return [d for d in raw.get("documenti", []) if isinstance(d, dict) and d.get("file")]


def _scrivi_elenco(pack: Path, documenti: list[dict[str, Any]]) -> None:
    file = _elenco_file(pack)
    nuovo = file.with_name(file.name + ".tmp")
    nuovo.write_text(json.dumps({
        "//": "I documenti PDF del pack: si caricano e si tolgono dalla pagina Sorgenti del cruscotto. "
              "Ogni capitolo diventa una sorgente in wiki/sources.",
        "documenti": documenti,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(nuovo, file)


def dichiarato(pack: Path, nome: str) -> Path | None:
    """Il percorso del PDF, se il pack lo dichiara e il file c'e'."""
    if not any(d["file"] == nome for d in elenco(pack)):
        return None
    percorso = (pack / CARTELLA / nome).resolve()
    if not percorso.is_relative_to((pack / CARTELLA).resolve()) or not percorso.is_file():
        return None
    return percorso


# ---------- nomi, indirizzi, id ----------

def nome_sicuro(nome: str) -> str:
    """Il nome del file com'e' sul disco e nell'indirizzo: minuscole, trattini, .pdf."""
    base = Path(nome or "").name
    base = base[:-4] if base.lower().endswith(".pdf") else base
    piatto = unicodedata.normalize("NFKD", base.lower())
    piatto = "".join(c for c in piatto if not unicodedata.combining(c))
    piatto = re.sub(r"[^a-z0-9]+", "-", piatto).strip("-")[:80].strip("-")
    return (piatto or "documento") + ".pdf"


def indirizzo(voce: dict[str, Any], backend: str) -> str:
    """Dove sta il PDF per chi legge: online, o servito dal backend."""
    if voce.get("indirizzo"):
        return str(voce["indirizzo"]).split("#")[0]
    if not backend:
        raise NonImportabile(
            "Serve un indirizzo da citare: scrivi dove sta il PDF online, oppure l'indirizzo "
            "pubblico del backend nella pagina Widget, e il backend lo servirà lui.")
    return backend.rstrip("/") + PERCORSO + voce["file"]


def _id(file: str, dal: int) -> int:
    impronta = hashlib.sha1(f"{file}#{dal}".encode()).hexdigest()
    return BASE_ID + int(impronta[:12], 16) % BASE_ID


def _stem(file: str) -> str:
    return file[:-4] if file.endswith(".pdf") else file


# ---------- caricare e togliere ----------

def aggiungi(pack: Path, nome: str, dati: bytes, *, titolo: str = "", natura: str = "",
             indirizzo_pubblico: str = "", diritti: str = "", backend: str = "",
             massimo: int = CARATTERI_MAX) -> Esito:
    """Salva il PDF nel pack e ne scrive le sorgenti. Solleva `PdfIllegibile`
    o `NonImportabile` con una frase da mostrare."""
    if len(dati) > DIMENSIONE_MAX:
        raise NonImportabile(f"il file è troppo grande: il massimo è {DIMENSIONE_MAX // (1024 * 1024)} MB")
    doc = leggi(dati)
    if doc.scansionato:
        raise NonImportabile(
            "il PDF è fatto di immagini, come una scansione: il testo da leggere non c'è. "
            "Serve una versione con il testo, o un passaggio di OCR prima di caricarlo.")
    caps = capitoli(doc, massimo)
    if not caps:
        raise NonImportabile("il PDF non contiene testo da importare")
    config = SourcesConfig.load(pack / "sources.json")
    file = nome_sicuro(nome)
    impronta = hashlib.sha256(dati).hexdigest()[:16]
    documenti = elenco(pack)
    prima = next((d for d in documenti if d["file"] == file), None)
    voce = {
        "file": file,
        "titolo": " ".join(titolo.split()) or doc.titolo or _stem(file).replace("-", " ").capitalize(),
        "natura": natura or config.default_nature,
        "indirizzo": " ".join(indirizzo_pubblico.split()),
        "diritti": " ".join(diritti.split()),
        "caricato": (prima or {}).get("caricato") or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "impronta": impronta,
        "pagine": len(doc.pagine),
        "capitoli": len(caps),
    }
    base = indirizzo(voce, backend)
    invariato = prima == voce and (pack / CARTELLA / file).is_file()
    if not invariato:
        cartella = pack / CARTELLA
        cartella.mkdir(exist_ok=True)
        if not (cartella / file).is_file() or (prima or {}).get("impronta") != impronta:
            (cartella / file).write_bytes(dati)
        store = SourceStore(config.output_dir)
        _togli_sorgenti(store, file)
        for c in caps:
            store.write(_sorgente(voce, c, base))
        store.write_index()
        _scrivi_elenco(pack, [d for d in documenti if d["file"] != file] + [voce])
    return Esito(file, voce["titolo"], len(doc.pagine), len(caps), invariato)


def _sorgente(voce: dict[str, Any], c, base: str) -> Source:
    return Source(
        id=_id(voce["file"], c.dal),
        tipo=TIPO,
        slug=f"{_stem(voce['file'])}-p{c.dal}",
        url=f"{base}#page={c.dal}",
        titolo=f"{voce['titolo']} — {c.titolo}",
        pubblicato=voce["caricato"],
        modificato=voce["caricato"],
        categorie=[],
        natura=voce["natura"],
        parole=word_count(c.testo),
        corpo=c.testo,
        altri={"documento": voce["file"], "pagine": f"{c.dal}-{c.al}", "diritti": voce.get("diritti", "")},
    )


def _togli_sorgenti(store: SourceStore, file: str) -> list[str]:
    tolte = []
    for path, dati in store.all_frontmatter():
        if dati.get("tipo") == TIPO and dati.get("documento") == file:
            path.unlink()
            tolte.append(path.name)
    return tolte


def togli(pack: Path, file: str) -> int:
    """Toglie il PDF, le sue informazioni e le sue sorgenti. Restituisce
    quante sorgenti se ne sono andate."""
    documenti = elenco(pack)
    if not any(d["file"] == file for d in documenti):
        raise KeyError(file)
    config = SourcesConfig.load(pack / "sources.json")
    store = SourceStore(config.output_dir)
    tolte = _togli_sorgenti(store, file)
    store.write_index()
    percorso = (pack / CARTELLA / file)
    if percorso.is_file():
        percorso.unlink()
    _scrivi_elenco(pack, [d for d in documenti if d["file"] != file])
    return len(tolte)


__all__ = ["Esito", "NonImportabile", "PdfIllegibile", "aggiungi", "dichiarato", "elenco",
           "indirizzo", "nome_sicuro", "togli"]
