"""L'accesso al cruscotto: password, sessione, tentativi.

Il cruscotto legge conversazioni di pazienti e accetta chiavi API: il token
pubblico delle installazioni non basta. Tutto con la libreria standard:
scrypt per la password, HMAC-SHA256 per firmare la sessione.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import deque

# Parametri di scrypt: abbastanza costosi da rendere lento indovinare una
# password rubata insieme al .env, abbastanza leggeri per un login.
_N, _R, _P = 2**14, 8, 1

DURATA_SESSIONE_S = 8 * 3600
COOKIE = "knobot_admin"


# ---------- la password ----------

def hash_password(password: str) -> str:
    """La riga da mettere nel .env: `scrypt$n$r$p$sale$hash`."""
    sale = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=sale, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${sale.hex()}${h.hex()}"


def verifica_password(password: str, salvato: str) -> bool:
    try:
        tipo, n, r, p, sale, h = salvato.split("$")
        if tipo != "scrypt":
            return False
        calcolato = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(sale), n=int(n), r=int(r), p=int(p)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(calcolato.hex(), h)


# ---------- la sessione ----------

def _firma(segreto: str, dati: str) -> str:
    return hmac.new(segreto.encode(), dati.encode(), hashlib.sha256).hexdigest()


def crea_sessione(utente: str, segreto: str, ora: float | None = None) -> str:
    """Il valore del cookie: chi, fino a quando, e la firma."""
    scade = int((ora or time.time()) + DURATA_SESSIONE_S)
    dati = base64.urlsafe_b64encode(f"{utente}|{scade}".encode()).decode()
    return f"{dati}.{_firma(segreto, dati)}"


def leggi_sessione(valore: str | None, segreto: str, ora: float | None = None) -> str | None:
    """L'utente della sessione, o None se il cookie e' alterato o scaduto."""
    if not valore or not segreto or "." not in valore:
        return None
    dati, firma = valore.rsplit(".", 1)
    if not hmac.compare_digest(firma, _firma(segreto, dati)):
        return None
    try:
        utente, scade = base64.urlsafe_b64decode(dati.encode()).decode().rsplit("|", 1)
        if int(scade) < (ora or time.time()):
            return None
    except (ValueError, UnicodeDecodeError):
        return None
    return utente


# ---------- i tentativi ----------

class Tentativi:
    """Cinque tentativi sbagliati in un minuto, poi si aspetta.

    Contati per tutto il cruscotto, non per indirizzo: il backend non scrive
    IP (Fase 9), e un amministratore solo non ha bisogno di distinguere chi
    sbaglia.
    """

    def __init__(self, massimo: int = 5, finestra_s: float = 60.0) -> None:
        self.massimo = massimo
        self.finestra_s = finestra_s
        self._errori: deque[float] = deque()

    def _pulisci(self, ora: float) -> None:
        while self._errori and ora - self._errori[0] > self.finestra_s:
            self._errori.popleft()

    def attesa(self, ora: float | None = None) -> int:
        """Quanti secondi aspettare prima di poter riprovare; 0 se si puo'."""
        ora = ora or time.monotonic()
        self._pulisci(ora)
        if len(self._errori) < self.massimo:
            return 0
        return max(1, int(self.finestra_s - (ora - self._errori[0])) + 1)

    def sbagliato(self, ora: float | None = None) -> None:
        self._errori.append(ora or time.monotonic())

    def riuscito(self) -> None:
        self._errori.clear()
