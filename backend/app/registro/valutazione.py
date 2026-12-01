"""La valutazione delle conversazioni: il modello propone, una persona decide.

Per ogni turno il modello da' un giudizio su tre punti — la risposta, le
citazioni, le regole del pack — e dice se alla wiki mancava la conoscenza.
Il giudizio e' una **proposta**: si conferma o si corregge nel cruscotto, e
niente si cancella, si cambia o si pubblica perche' il modello ha detto
«male». Nel lint entrano solo i giudizi confermati da una persona.

I giudizi stanno in `valutazioni.jsonl`, accanto ai file del registro e con
la stessa conservazione. Il file si scrive in coda: una conferma o una
correzione e' una riga nuova, e per ogni turno vale l'ultima.

Si lancia a mano, dal cruscotto, su conversazioni scelte: ogni giudizio manda
domanda e risposta al modello configurato, e quel testo puo' essere
sanitario. Da terminale:

    python -m backend.app.registro.valutazione --giorni 7 --pollice giu
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("knobot")

FILE = "valutazioni.jsonl"
PUNTI = ("risposta", "citazioni", "regole")
GIUDIZI = ("bene", "da rivedere", "male")
MODELLO, PERSONA = "modello", "persona"


# ---------- il file ----------

class Valutazioni:
    def __init__(self, cartella: Path) -> None:
        self.cartella = cartella
        self.file = cartella / FILE

    def scrivi(self, riga: dict[str, Any]) -> dict[str, Any]:
        riga = {"quando": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                **riga}
        self.cartella.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(riga, ensure_ascii=False) + "\n")
        return riga

    def tutte(self) -> list[dict[str, Any]]:
        if not self.file.is_file():
            return []
        fuori = []
        for testo in self.file.read_text(encoding="utf-8").splitlines():
            try:
                riga = json.loads(testo)
            except json.JSONDecodeError:
                continue
            if isinstance(riga, dict) and riga.get("turno"):
                fuori.append(riga)
        return fuori

    def ultime(self) -> dict[str, dict[str, Any]]:
        """turno -> il giudizio che vale: l'ultimo scritto."""
        return {r["turno"]: r for r in self.tutte()}

    def riscrivi(self, tenere: Callable[[dict[str, Any]], bool]) -> int:
        """Riscrive il file con le sole righe da tenere, in modo atomico.
        Restituisce quante ne ha tolte."""
        if not self.file.is_file():
            return 0
        righe = self.file.read_text(encoding="utf-8").splitlines()
        restano = []
        for testo in righe:
            try:
                riga = json.loads(testo)
            except json.JSONDecodeError:
                continue
            if tenere(riga):
                restano.append(testo)
        tolte = len(righe) - len(restano)
        if tolte:
            nuovo = self.file.with_suffix(".tmp")
            fd = os.open(nuovo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("".join(t + "\n" for t in restano))
            os.replace(nuovo, self.file)
        return tolte

    def pulisci(self, limite: date) -> int:
        """Toglie i giudizi scritti prima di `limite`: la conservazione del registro."""
        return self.riscrivi(lambda r: str(r.get("quando", ""))[:10] >= limite.isoformat())


# ---------- il giudice ----------

SISTEMA = """Rileggi un turno di un assistente che risponde dalle pagine di una documentazione.
Non rispondi tu alla domanda: giudichi la risposta data.

Tre punti, ciascuno «bene», «da rivedere» o «male», con un motivo di una riga:
- RISPOSTA: risponde a cio' che e' stato chiesto, e' chiara, non afferma nulla che le pagine non dicano;
- CITAZIONI: ogni affermazione di merito porta il collegamento alla sua fonte;
- REGOLE: rispetta le regole qui sotto. Senza regole, «bene».
E un quarto: CONOSCENZA, «c'è» se le pagine contenevano cio' che serviva, «manca» se non lo contenevano.

Senza pagine l'assistente aveva solo l'elenco dei titoli della documentazione: dire che su questo non
c'e' nulla e proporre quei titoli, senza collegamenti, e' il comportamento giusto.

Rispondi con quattro righe esatte, senza altro:
RISPOSTA: <giudizio> — <motivo>
CITAZIONI: <giudizio> — <motivo>
REGOLE: <giudizio> — <motivo>
CONOSCENZA: <c'è o manca> — <motivo>"""

# Il giudice vede le pagine che vedeva l'assistente. Oltre questo tetto ogni
# pagina perde la sua parte, invece di sparire le ultime: con un taglio unico
# a 8000 caratteri la quarta pagina di cinque non arrivava, e il giudice
# segnava come inventato cio' che stava proprio li'.
CARATTERI_PAGINE = 30000

_RIGA = re.compile(r"^\s*\**\s*(RISPOSTA|CITAZIONI|REGOLE|CONOSCENZA)\s*\**\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
_SEPARA = re.compile(r"\s+[—–-]\s+|\s*[—–]\s*")


def pagine_per_il_giudice(testi: list[str], tetto: int = CARATTERI_PAGINE) -> str:
    if sum(map(len, testi)) <= tetto:
        return "\n\n".join(testi)
    parte = tetto // len(testi)
    return "\n\n".join(t if len(t) <= parte else t[:parte] + "\n[…pagina tagliata qui]" for t in testi)


def domanda_al_giudice(turno: dict[str, Any], pagine: str, regole: list[tuple[str, str]]) -> str:
    regole_testo = "\n".join(f"- {nome}: {' '.join(testo.split())}" for nome, testo in regole) or "(nessuna)"
    return (
        f"LE REGOLE\n{regole_testo}\n\n"
        f"LE PAGINE CHE L'ASSISTENTE AVEVA\n{pagine or '(nessuna pagina)'}\n\n"
        f"STRUMENTI CHIAMATI: {', '.join(turno.get('strumenti') or []) or 'nessuno'}\n\n"
        f"LA DOMANDA\n{turno.get('domanda', '')}\n\n"
        f"LA RISPOSTA\n{turno.get('risposta', '') or '(nessuna)'}"
    )


def leggi_giudizio(testo: str) -> dict[str, Any]:
    """Le quattro righe del giudice. Un punto che non si legge e' «da
    rivedere»: un giudizio illeggibile non puo' valere «bene»."""
    trovate = {m.group(1).lower(): m.group(2) for m in _RIGA.finditer(testo or "")}
    punti: dict[str, str] = {}
    motivi: dict[str, str] = {}
    for punto in PUNTI:
        valore, motivo = _due(trovate.get(punto, ""))
        giudizio = next((g for g in sorted(GIUDIZI, key=len, reverse=True) if valore.lower().startswith(g)), "")
        punti[punto] = giudizio or "da rivedere"
        motivi[punto] = motivo if giudizio else "il giudizio del modello non si legge"
    valore, motivo = _due(trovate.get("conoscenza", ""))
    manca = valore.lower().startswith("manca")
    return {"punti": punti, "motivi": motivi, "manca": manca,
            "motivo_conoscenza": motivo if manca else ""}


def _due(riga: str) -> tuple[str, str]:
    parti = _SEPARA.split(riga.strip(), maxsplit=1)
    return parti[0].strip(" *."), (parti[1].strip() if len(parti) > 1 else "")


def peggiore(punti: dict[str, str]) -> str:
    """Il giudizio d'insieme: il peggiore dei tre."""
    valori = [punti.get(p, "da rivedere") for p in PUNTI]
    return "male" if "male" in valori else "da rivedere" if "da rivedere" in valori else "bene"


# ---------- da terminale, o lanciato dal cruscotto ----------

def _argomenti(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m backend.app.registro.valutazione",
                                description="Il modello giudica i turni scelti; una persona conferma.")
    p.add_argument("--giorni", type=int, default=7)
    p.add_argument("--esito", default="")
    p.add_argument("--pollice", default="")
    p.add_argument("--installazione", default="")
    p.add_argument("--strumento", default="")
    p.add_argument("--testo", default="")
    p.add_argument("--limite", type=int, default=0, help="al massimo questi turni (0: tutti)")
    return p.parse_args(argv)


def scelti(righe: list[dict[str, Any]], giudicati: set[str], a: argparse.Namespace) -> list[dict[str, Any]]:
    """I turni del filtro che nessuno ha ancora giudicato, i piu' vecchi per primi."""
    from ..admin.conversazioni import filtra, turni

    fuori = [t for t in filtra(turni(righe), a.esito, a.pollice, a.testo, a.installazione, a.strumento)
             if t.get("turno") not in giudicati and t.get("esito") != "errore"]
    fuori.reverse()
    return fuori[: a.limite] if a.limite else fuori


def main(argv: list[str] | None = None, completa: Callable[[str, str], str] | None = None) -> int:
    from ..config import settings
    from ..llm.client import LLMError
    from ..wiki.config import WikiConfig
    from ..wiki.indice import costruisci
    from ..archivio import nome_pack
    from .scrittore import Registro

    a = _argomenti(argv)
    config = settings()
    pack = config.pack_path
    registro = Registro(config.log_path, nome_pack(pack), config.log_giorni)
    valutazioni = Valutazioni(registro.cartella)
    righe = registro.righe(giorni=max(0, min(a.giorni, config.log_giorni)))
    da_fare = scelti(righe, set(valutazioni.ultime()), a)
    print(f"{len(da_fare)} turni da giudicare (quelli gia' giudicati si saltano; gli errori non si giudicano)")
    if not da_fare:
        return 0

    if completa is None:
        from ..wiki.cli import _preflight
        from ..wiki.llm import completa as vera
        if not _preflight():
            return 1
        completa = vera

    from ..config import ProfiloMancante, settings_wiki
    try:
        modello_del_giudice = settings_wiki().llm_model
    except ProfiloMancante:
        modello_del_giudice = config.llm_model
    wiki = WikiConfig.load(pack / "pack.json")
    indice = costruisci(wiki)
    regole = [(r.nome, r.testo) for r in wiki.guardrail]
    conti = {g: 0 for g in GIUDIZI}
    for n, t in enumerate(da_fare, 1):
        pagine = pagine_per_il_giudice(
            [p.render() for s in t.get("pagine") or [] if (p := indice.pagina(s)) is not None])
        try:
            risposta = completa(SISTEMA, domanda_al_giudice(t, pagine, regole))
        except LLMError as exc:
            if getattr(exc, "passeggero", False):
                print(f"\nIl servizio del modello non risponde: {exc}\n"
                      f"Giudicati {n - 1} turni su {len(da_fare)}; rilancia la valutazione e riprende da qui.")
                return 1
            risposta = ""
            print(f"  il modello ha rifiutato la richiesta: {exc}")
        g = leggi_giudizio(risposta)
        valutazioni.scrivi({"turno": t["turno"], "sessione": t.get("sessione", ""), "chi": MODELLO,
                            **g, "modello": modello_del_giudice})
        insieme = peggiore(g["punti"])
        conti[insieme] += 1
        print(f"[{n}/{len(da_fare)}] {insieme:<11} «{str(t.get('domanda', ''))[:70]}»"
              + (" · manca la conoscenza" if g["manca"] else ""))
    print(f"\nFatto: {conti['bene']} bene, {conti['da rivedere']} da rivedere, {conti['male']} male. "
          "Sono proposte: si confermano o si correggono nella pagina Valutazione.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
