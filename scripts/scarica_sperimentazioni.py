"""Scarica dal server MCP tutte le sperimentazioni su una malattia.

    python scripts/scarica_sperimentazioni.py --malattia glioblastoma

Perche' uno script e non uno strumento dell'agente. `get_all_trials` e'
**negato** in `mcp_servers.json`, e resta negato: sono 876.594 caratteri,
circa 219.000 token, e in una conversazione non ci starebbero mai. Il diniego
riguarda cosa il modello puo' chiamare mentre risponde a un paziente, non cosa
il progetto puo' chiedere al proprio server per scriverlo su disco. Qui non
c'e' nessun modello: si chiede, si salva, si guarda.

Produce tre cose nella cartella indicata:

- `<malattia>-grezzo.json`  la risposta del server, intatta;
- `<malattia>.sqlite`       studi, sedi e interventi in tre tabelle;
- `<malattia>.csv`          la tabella degli studi, per aprirla e basta.

Di ogni studio si tiene da quale registro viene — ClinicalTrials.gov oppure
CTIS, l'europeo — che e' l'informazione che nessuno dei due elenchi porta da
solo.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import functools
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

RADICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RADICE))

# Il client SSE rifiuta un evento sopra un mebibyte, e l'elenco completo ne
# pesa tre. Il limite si toglie **qui e solo qui**: in conversazione e' una
# difesa giusta — tre megabyte arrivati in un turno sarebbero un guaio, non
# un dato — mentre uno scarico su disco quel dato lo vuole intero.
import httpx2  # noqa: E402

httpx2.EventSource = functools.partial(httpx2.EventSource, max_event_size=None)

from backend.app.config import settings  # noqa: E402
from backend.app.mcpclient.registry import Registro  # noqa: E402
from backend.app.wiki.config import WikiConfig  # noqa: E402


def registro_di(codice: str) -> str:
    """Da quale registro viene uno studio, dal suo codice.

    ClinicalTrials.gov usa NCT seguito da otto cifre; CTIS usa un codice
    europeo come `2023-505701-14-00`. Non e' una supposizione: sono due
    formati che non si assomigliano.
    """
    if codice.upper().startswith("NCT"):
        return "clinicaltrials.gov"
    if codice and codice[0].isdigit():
        return "ctis"
    return "sconosciuto"


async def _chiedi(server, malattia: str, paese: str | None) -> list[dict[str, Any]]:
    argomenti: dict[str, Any] = {"disease": malattia}
    if paese:
        argomenti["country"] = paese
    # Mezz'ora: uno scarico grosso non e' una conversazione, e il valore
    # predefinito di cinque minuti vale per quella.
    async with server.sessione(attesa=1800) as sessione:
        esito = await sessione.call_tool(
            "get_all_trials", argomenti, read_timeout_seconds=1800.0
        )
    pezzi = [t for t in (getattr(b, "text", None) for b in esito.content) if t]
    return json.loads("".join(pezzi)).get("trials") or []


async def scarica(malattia: str, paese: str | None) -> list[dict[str, Any]]:
    """Tutti gli studi su una malattia: una domanda sola.

    Ci sono voluti tre tentativi per arrivare qui, e vale la pena scriverlo.
    Senza `country` la chiamata falliva con «Connection closed», e sembrava
    che il server non reggesse la risposta: ho costruito un giro che chiedeva
    paese per paese, allargandosi. Trovava 471 studi su 1687 — meno di un
    terzo — perche' uno studio senza sedi, o con sedi in un paese mai
    raggiunto, non compariva mai.

    Il server non c'entrava. L'errore vero, sotto il gruppo di eccezioni, era
    `SSEError: Server-sent event exceeded the 1048576 byte limit`: il client
    SSE rifiuta un evento sopra un mebibyte, e questa risposta ne pesa tre.
    Tolto il limite qui sotto, la domanda senza paese risponde in due secondi.
    """
    config = settings()
    wiki = WikiConfig.load()
    registro = Registro(config.mcp_servers_path, wiki.parole_vuote)
    registro.carica()
    server = registro.servers["clinicaltrials"]
    inizio = time.monotonic()
    studi = await _chiedi(server, malattia, paese)
    print(f"{len(studi)} studi in {time.monotonic() - inizio:.0f} s"
          + (f" ({paese})" if paese else ""))
    return studi


def _valore(voce: dict[str, Any], *nomi: str) -> Any:
    """Il primo campo che esiste, fra quelli che potrebbe chiamarsi.

    Il server e' di casa e puo' cambiare i nomi: meglio provarne qualcuno che
    rompersi su una chiave rinominata.
    """
    for nome in nomi:
        if nome in voce and voce[nome] not in (None, "", [], {}):
            return voce[nome]
    return None


def _testo(valore: Any) -> str:
    if valore is None:
        return ""
    if isinstance(valore, (list, tuple)):
        return " | ".join(_testo(v) for v in valore)
    if isinstance(valore, dict):
        return json.dumps(valore, ensure_ascii=False)
    return str(valore)


def costruisci(studi: list[dict[str, Any]], base: Path, malattia: str) -> None:
    """Tre tabelle: gli studi, le loro sedi, i loro interventi.

    I campi sono quelli che il server manda davvero — niente stato, niente
    data di inizio, niente sponsor: non ci sono, e una colonna sempre vuota
    fa credere che il dato manchi invece che non esistere.
    """
    percorso = base / f"{malattia}.sqlite"
    percorso.unlink(missing_ok=True)
    db = sqlite3.connect(percorso)
    db.executescript(
        """
        CREATE TABLE studi (
            codice TEXT PRIMARY KEY,
            registro TEXT,
            titolo TEXT,
            sommario TEXT,
            fasi TEXT,
            tipo TEXT,
            conclusione TEXT,
            indirizzo TEXT,
            criteri TEXT,
            paesi TEXT,
            sedi INTEGER,
            grezzo TEXT
        );
        CREATE TABLE sedi (
            codice TEXT, struttura TEXT, citta TEXT, regione TEXT, paese TEXT
        );
        CREATE TABLE interventi (
            codice TEXT, tipo TEXT, nome TEXT
        );
        CREATE INDEX sedi_codice ON sedi(codice);
        CREATE INDEX sedi_paese ON sedi(paese);
        CREATE INDEX interventi_codice ON interventi(codice);
        CREATE INDEX interventi_nome ON interventi(nome);
        CREATE INDEX studi_registro ON studi(registro);
        """
    )

    for studio in studi:
        codice = _testo(_valore(studio, "NCTId", "nct_id", "id", "euct_id"))
        luoghi = _valore(studio, "Locations", "locations") or []
        paesi = sorted({_testo(l.get("country")) for l in luoghi if isinstance(l, dict)} - {""})
        criteri = _valore(studio, "EligibilityModule", "eligibility") or {}
        db.execute(
            "INSERT OR REPLACE INTO studi VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                codice,
                registro_di(codice),
                _testo(_valore(studio, "BriefTitle", "title")),
                _testo(_valore(studio, "BriefSummary", "summary")),
                _testo(_valore(studio, "Phases", "phase")),
                _testo(_valore(studio, "StudyType", "study_type")),
                _testo(_valore(studio, "CompletionDate", "completion_date")),
                _testo(_valore(studio, "StudyUrl", "url")),
                criteri.get("eligibilityCriteria", "") if isinstance(criteri, dict)
                else _testo(criteri),
                " | ".join(paesi),
                len(luoghi),
                json.dumps(studio, ensure_ascii=False),
            ),
        )
        for luogo in luoghi:
            if isinstance(luogo, dict):
                db.execute(
                    "INSERT INTO sedi VALUES (?,?,?,?,?)",
                    (
                        codice,
                        _testo(luogo.get("facility")),
                        _testo(luogo.get("city")),
                        _testo(luogo.get("state")),
                        _testo(luogo.get("country")),
                    ),
                )
        # Tipo e nome arrivano come due elenchi paralleli, non come oggetti.
        tipi = _valore(studio, "InterventionType") or []
        nomi = _valore(studio, "InterventionName") or []
        if isinstance(nomi, str):
            nomi, tipi = [nomi], [_testo(tipi)]
        for i, nome in enumerate(nomi):
            db.execute(
                "INSERT INTO interventi VALUES (?,?,?)",
                (codice, _testo(tipi[i]) if i < len(tipi) else "", _testo(nome)),
            )
    db.commit()

    colonne = [d[1] for d in db.execute("PRAGMA table_info(studi)")]
    colonne.remove("grezzo")  # nel csv non ci sta, e nel database c'e'
    with (base / f"{malattia}.csv").open("w", encoding="utf-8", newline="") as f:
        scrittore = csv.writer(f)
        scrittore.writerow(colonne)
        scrittore.writerows(db.execute(f"SELECT {','.join(colonne)} FROM studi"))

    def conta(query: str) -> str:
        return "\n".join(f"  {a}: {b}" for a, b in db.execute(query))

    print(f"\nstudi: {db.execute('SELECT count(*) FROM studi').fetchone()[0]}")
    print(conta("SELECT registro, count(*) FROM studi GROUP BY 1 ORDER BY 2 DESC"))
    print(f"  sedi: {db.execute('SELECT count(*) FROM sedi').fetchone()[0]}"
          f" in {db.execute('SELECT count(DISTINCT paese) FROM sedi').fetchone()[0]} paesi")
    print(f"  interventi: {db.execute('SELECT count(*) FROM interventi').fetchone()[0]}"
          f", {db.execute('SELECT count(DISTINCT nome) FROM interventi').fetchone()[0]} distinti")
    print("\nfasi:")
    print(conta("SELECT fasi, count(*) FROM studi GROUP BY 1 ORDER BY 2 DESC LIMIT 8"))
    db.close()
    print(f"\n{percorso}\n{base / f'{malattia}.csv'}")


def _numero(valore: Any) -> int | None:
    try:
        return int(str(valore).strip())
    except (TypeError, ValueError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--malattia", default="glioblastoma")
    parser.add_argument(
        "--paese", default=None,
        help="limita a un paese; senza, tutti",
    )
    parser.add_argument("--dove", default="dati", help="cartella di destinazione")
    args = parser.parse_args()

    base = Path(args.dove)
    base.mkdir(parents=True, exist_ok=True)
    studi = asyncio.run(scarica(args.malattia, args.paese))
    grezzo = base / f"{args.malattia}-grezzo.json"
    grezzo.write_text(
        json.dumps({"trials": studi}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"\n{grezzo}")
    costruisci(studi, base, args.malattia)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
