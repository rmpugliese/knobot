"""Il registro delle conversazioni: un file JSONL al giorno, per pack.

Serve a capire dove la conoscenza manca, non a sapere chi ha scritto. Una
riga per turno, scritta in coda: si legge con `jq`, si cancella per data.
Le domande e le risposte arrivano qui gia' ripulite dei contatti
(`redazione.redigi`), e i file sono leggibili solo dal servizio, perche'
contengono testo che puo' essere sanitario.

**Il registro non ferma mai un turno.** Un disco pieno o un permesso
sbagliato si scrivono nel log del server; chi sta scrivendo riceve comunque
la risposta.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .redazione import redigi

log = logging.getLogger("knobot")

# Un collegamento in una risposta: [testo](indirizzo).
_CITAZIONE = re.compile(r"\]\((https?://[^)\s]+)\)")

# Solo questi file si cancellano: uno estraneo nella cartella resta.
_GIORNO = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")


class Registro:
    def __init__(self, cartella: Path, pack: str, giorni: int = 90) -> None:
        self.cartella = cartella / pack
        self.pack = pack
        self.giorni = giorni
        self._pulito_il = ""
        # Le quote gia' scritte, per installazione: il minuto dell'ultima.
        self._quote: dict[str, str] = {}

    # ---------- scrittura ----------

    def turno(
        self,
        *,
        sessione: str,
        turno: str,
        installazione: str,
        modello: str,
        domanda: str,
        risposta: str,
        esito: str,
        traccia: Any,
    ) -> None:
        """Una riga per turno: cosa e' stato chiesto, cosa e' stato risposto,
        e come ci si e' arrivati."""
        self._scrivi({
            "tipo": "turno",
            "sessione": sessione,
            "turno": turno,
            "installazione": installazione,
            "pack": self.pack,
            "modello": modello,
            "lingua": getattr(traccia, "lingua", ""),
            "domanda": redigi(domanda),
            "risposta": redigi(risposta),
            "esito": esito,
            # Quante fonti diverse cita la risposta: un dato per chi rilegge
            # (il cruscotto della Fase 10 potra' filtrarle), non una lacuna.
            "citazioni": len(set(_CITAZIONE.findall(risposta))),
            "scelta": getattr(traccia, "scelta", ""),
            "strumenti": list(getattr(traccia, "strumenti", [])),
            "pagine": list(getattr(traccia, "pagine_recuperate", [])),
            "rimedi": getattr(traccia, "rimedi", 0),
            "motivi": list(getattr(traccia, "motivi", [])),
            "tempi": dict(getattr(traccia, "tempi", {})),
            "azione": getattr(traccia, "azione", ""),
            # Le volte che il servizio del modello era occupato e si e'
            # riprovato: il motivo e i secondi. La Home conta i turni.
            "attese": list(getattr(traccia, "attese", [])),
        })

    def azione(self, turno: str, azione: str, esito: str) -> None:
        """Com'e' finita un'azione proposta nel turno: «inviata» o «errore».
        Niente di cio' che la persona ha scritto nel modulo."""
        self._scrivi({"tipo": "azione", "turno": turno, "azione": azione, "esito": esito})

    def quota(self, installazione: str) -> None:
        """Un'installazione ha superato la sua quota. Nessun testo: solo chi
        e quando. Una riga al minuto per installazione, non una per
        richiesta rifiutata, cosi' chi martella non riempie il disco."""
        minuto = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        if self._quote.get(installazione) == minuto:
            return
        self._quote[installazione] = minuto
        self._scrivi({"tipo": "quota", "installazione": installazione})

    def feedback(self, turno: str, valore: str) -> None:
        """Il pollice, nello stesso file del giorno, legato al turno."""
        self._scrivi({"tipo": "feedback", "turno": turno, "valore": valore})

    def _scrivi(self, riga: dict[str, Any]) -> None:
        try:
            ora = datetime.now(timezone.utc)
            giorno = ora.strftime("%Y-%m-%d")
            if giorno != self._pulito_il:
                # Il primo turno di un giorno nuovo fa la pulizia: un servizio
                # che gira per mesi senza riavvii la fa lo stesso.
                self.pulisci(ora.date())
                self._pulito_il = giorno
            self.cartella.mkdir(parents=True, exist_ok=True)
            os.chmod(self.cartella, 0o700)
            percorso = self.cartella / f"{giorno}.jsonl"
            fd = os.open(percorso, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            testo = json.dumps(
                {"quando": ora.isoformat(timespec="seconds").replace("+00:00", "Z"), **riga},
                ensure_ascii=False,
            )
            with os.fdopen(fd, "a", encoding="utf-8") as file:
                file.write(testo + "\n")
        except OSError as exc:
            log.warning("registro non scritto: %s", exc)

    # ---------- conservazione ----------

    def pulisci(self, oggi: date | None = None) -> list[Path]:
        """Cancella i file piu' vecchi di `giorni`. Restituisce quelli tolti."""
        oggi = oggi or datetime.now(timezone.utc).date()
        limite = oggi - timedelta(days=self.giorni)
        tolti: list[Path] = []
        if not self.cartella.is_dir():
            return tolti
        for file in self.cartella.iterdir():
            m = _GIORNO.match(file.name)
            if not m:
                continue
            try:
                giorno = date.fromisoformat(m.group(1))
            except ValueError:
                continue
            if giorno < limite:
                try:
                    file.unlink()
                    tolti.append(file)
                except OSError as exc:
                    log.warning("registro: %s non cancellato: %s", file.name, exc)
        if tolti:
            log.info("registro: %d giorni oltre i %d cancellati", len(tolti), self.giorni)
        # I giudizi sulle conversazioni durano quanto le conversazioni.
        try:
            from .valutazione import Valutazioni
            Valutazioni(self.cartella).pulisci(limite)
        except OSError as exc:
            log.warning("registro: valutazioni non ripulite: %s", exc)
        return tolti

    # ---------- lettura ----------

    def righe(self, giorni: int | None = None) -> list[dict[str, Any]]:
        """Le righe degli ultimi `giorni` (tutti quelli conservati, se None)."""
        if not self.cartella.is_dir():
            return []
        oggi = datetime.now(timezone.utc).date()
        da = oggi - timedelta(days=giorni if giorni is not None else self.giorni)
        fuori: list[dict[str, Any]] = []
        for file in sorted(self.cartella.iterdir()):
            m = _GIORNO.match(file.name)
            if not m or date.fromisoformat(m.group(1)) < da:
                continue
            for riga in file.read_text(encoding="utf-8").splitlines():
                try:
                    fuori.append(json.loads(riga))
                except json.JSONDecodeError:
                    continue
        return fuori
