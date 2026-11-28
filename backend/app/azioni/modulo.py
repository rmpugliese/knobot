"""Il modulo di un'azione: cosa propone il modello, cosa controlla il codice,
e il gettone che lega una conferma al turno che l'ha proposta.

Il modello propone (oggetto, riassunto); la persona corregge e conferma; il
codice controlla e solo allora l'azione parte. Il gettone vale una volta sola,
per quella sessione e quell'azione, e scade: una conferma non si puo'
riprodurre ne' spostare su un'altra conversazione.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any

from .campi import Campo

EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[A-Za-z]{2,}$")
TELEFONO = re.compile(r"^\+?[0-9 ()./-]{6,20}$")
MISURE = {"testo": 200, "testo_lungo": 4000, "email": 254, "telefono": 20, "scelta": 200}


def _misura(c: Campo) -> int:
    return c.massimo or MISURE.get(c.tipo, 200)


def proposta(testo: str, campi: tuple[Campo, ...]) -> dict[str, str]:
    """I valori che il modello propone, letti dal suo JSON.

    Si tengono solo i campi che il modello puo' proporre, come testo, entro
    la loro misura; una scelta solo se e' fra le opzioni. Il resto si scarta
    senza dirlo: e' il modello che ha sbagliato, non la persona.
    """
    m = re.search(r"\{.*\}", testo or "", re.DOTALL)
    try:
        dati = json.loads(m.group(0)) if m else {}
    except ValueError:
        dati = {}
    if not isinstance(dati, dict):
        return {}
    fuori: dict[str, str] = {}
    for c in campi:
        if not c.dal_modello or c.nome not in dati:
            continue
        valore = str(dati[c.nome] or "").strip()
        if c.tipo == "scelta" and valore not in c.opzioni:
            continue
        if valore:
            fuori[c.nome] = valore[: _misura(c)]
    return fuori


def valida(valori: dict[str, Any], campi: tuple[Campo, ...]) -> tuple[dict[str, str], dict[str, str]]:
    """(valori puliti, errori per campo). Senza errori, si puo' mandare."""
    puliti: dict[str, str] = {}
    errori: dict[str, str] = {}
    for c in campi:
        grezzo = valori.get(c.nome)
        if c.tipo == "casella":
            acceso = grezzo is True or str(grezzo).lower() in ("true", "si", "sì", "on", "1")
            if c.obbligatorio and not acceso:
                errori[c.nome] = "Serve il tuo consenso per mandare il messaggio." \
                    if c.nome == "consenso" else "Questa casella è obbligatoria."
            puliti[c.nome] = "sì" if acceso else "no"
            continue
        valore = str(grezzo or "").strip()
        if c.tipo in ("testo", "email", "telefono", "scelta"):
            # Una riga sola: un a capo in un'intestazione dell'email sarebbe
            # un'intestazione in piu'.
            valore = " ".join(valore.split())
        if not valore:
            if c.obbligatorio:
                errori[c.nome] = "Questo campo serve."
            continue
        if len(valore) > _misura(c):
            errori[c.nome] = f"Al massimo {_misura(c)} caratteri."
        elif c.tipo == "email" and not EMAIL.match(valore):
            errori[c.nome] = "Questo indirizzo non sembra un'email: controllalo."
        elif c.tipo == "telefono" and not TELEFONO.match(valore):
            errori[c.nome] = "Questo numero non sembra un telefono."
        elif c.tipo == "scelta" and valore not in c.opzioni:
            errori[c.nome] = "Scegli una delle voci."
        puliti[c.nome] = valore
    return puliti, errori


class GettoneNonValido(Exception):
    pass


class Moduli:
    """I gettoni dei moduli proposti: firmati, a tempo, da usare una volta."""

    def __init__(self, segreto: bytes | None = None, durata_s: int = 1800) -> None:
        # Un segreto per processo: un riavvio invalida i moduli aperti, e va
        # bene cosi' — la persona lo richiede, e nessun segreto da custodire.
        self._segreto = segreto or secrets.token_bytes(32)
        self.durata_s = durata_s
        self._usati: dict[str, float] = {}

    def emetti(self, sessione: str, turno: str, azione: str, ora: float | None = None) -> str:
        dati = {"s": sessione, "t": turno, "a": azione, "e": int((ora or time.time()) + self.durata_s)}
        corpo = base64.urlsafe_b64encode(json.dumps(dati, separators=(",", ":")).encode()).decode()
        firma = hmac.new(self._segreto, corpo.encode(), hashlib.sha256).hexdigest()
        return f"{corpo}.{firma}"

    def leggi(self, gettone: str, sessione: str, ora: float | None = None) -> dict[str, Any]:
        """I dati del gettone, se vale per questa sessione; senza consumarlo."""
        ora = ora or time.time()
        try:
            corpo, firma = gettone.rsplit(".", 1)
        except (AttributeError, ValueError):
            raise GettoneNonValido("modulo non riconosciuto") from None
        atteso = hmac.new(self._segreto, corpo.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(atteso, firma):
            raise GettoneNonValido("modulo non riconosciuto")
        dati = json.loads(base64.urlsafe_b64decode(corpo.encode()))
        if dati.get("s") != sessione:
            raise GettoneNonValido("il modulo è di un'altra conversazione")
        if dati.get("e", 0) < ora:
            raise GettoneNonValido("il modulo è scaduto: chiedi di nuovo di scrivere")
        if gettone in self._usati:
            raise GettoneNonValido("questo messaggio è già stato mandato")
        return dati

    def consuma(self, gettone: str, ora: float | None = None) -> None:
        ora = ora or time.time()
        self._usati[gettone] = ora + self.durata_s
        # Chi e' scaduto non serve piu' ricordarlo.
        for g, fine in list(self._usati.items()):
            if fine < ora:
                del self._usati[g]
