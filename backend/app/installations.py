"""Installazioni: un sito, un token, le sue origini e la sua quota.

Il token e' pubblico. Sta nello snippet di una pagina che chiunque puo'
leggere: identifica l'installazione, non autentica nessuno. Serve a sapere chi
sta parlando, con quale configurazione e quale quota, e a poter revocare.

Il vincolo ai nomi DNS passa dall'intestazione `Origin`, che mette il browser e
che il JavaScript della pagina non puo' falsificare: ferma chi copia lo snippet
su un altro sito. Non ferma uno script fuori dal browser, che dichiara l'Origin
che vuole; li' difende il rate limit.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Un'origine come la scrive il browser: protocollo, nome e porta, niente
# percorso e niente barra finale. Il jolly vale per un livello di
# sottodominio (vedi `Installation.allows`).
ORIGINE = re.compile(r"(?:https?://|\*\.)[A-Za-z0-9.-]+(?::\d{1,5})?")
QUOTA_MASSIMA = 1000


class InstallazioneNonValida(ValueError):
    """Un cambio che non si salva, con il perche' da mostrare."""


def controlla_origine(origine: str) -> str:
    o = origine.strip().rstrip("/")  # la barra finale la incolla chi copia dal browser
    if not ORIGINE.fullmatch(o):
        raise InstallazioneNonValida(
            f"«{o}» non è un'origine: si scrive come https://www.sito.it, "
            "con protocollo e dominio, senza percorso."
        )
    return o.lower()


@dataclass(frozen=True)
class Installation:
    token: str
    name: str
    origins: tuple[str, ...] = ()
    rate_limit_per_minute: int = 20
    enabled: bool = True
    # Gli strumenti che questa installazione vede, per nome qualificato.
    # `None` significa «tutti quelli che il registro non nega»: uno strumento
    # negato per difetto non si accende dimenticandosi di elencarlo, si accende
    # solo scrivendolo qui.
    strumenti: tuple[str, ...] | None = None

    def allows(self, origin: str | None) -> bool:
        """Vero se la richiesta arriva da un'origine dichiarata.

        Un'origine assente non e' automaticamente un rifiuto: le richieste che
        non partono da una pagina (curl, un server, un test) non la mandano. Il
        controllo serve a legare il token a un sito, e la decisione su cosa
        farne sta a chi lo usa.
        """
        if not origin:
            return False
        origin = origin.rstrip("/").lower()
        for allowed in self.origins:
            allowed = allowed.rstrip("/").lower()
            if allowed == origin:
                return True
            if allowed.startswith("*."):
                # Il jolly vale per un livello di sottodominio e mai per il
                # dominio nudo: *.sito.it copre staging.sito.it, non sito.it.
                suffix = allowed[1:]  # ".sito.it"
                scheme, _, host = origin.partition("://")
                if host.endswith(suffix) and host.count(".") == suffix.count(".") and scheme:
                    return True
        return False


@dataclass
class InstallationRegistry:
    path: Path
    _by_token: dict[str, Installation] = field(default_factory=dict)
    # Il file com'e', per riscriverlo senza perdere le chiavi che il registro
    # non usa («pack», i commenti).
    _dati: dict[str, Any] = field(default_factory=dict)

    def load(self) -> None:
        self._by_token.clear()
        self._dati = {"installations": []}
        if not self.path.exists():
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self._dati = raw
        for entry in raw.get("installations", []):
            inst = Installation(
                token=entry["token"],
                name=entry.get("name", entry["token"][:12]),
                origins=tuple(entry.get("origins", [])),
                rate_limit_per_minute=int(entry.get("rate_limit_per_minute", 20)),
                enabled=bool(entry.get("enabled", True)),
                strumenti=(
                    tuple(entry["strumenti"]) if "strumenti" in entry else None
                ),
            )
            self._by_token[inst.token] = inst

    def find(self, token: str | None) -> Installation | None:
        return self._by_token.get(token) if token else None

    @property
    def active(self) -> list[Installation]:
        return [i for i in self._by_token.values() if i.enabled]

    def all_origins(self) -> list[str]:
        """Unione delle origini delle installazioni attive, per CORS.

        I jolly sono esclusi: CORS vuole origini esatte, e il controllo per
        sottodominio resta quello applicativo in `Installation.allows`.
        """
        seen: list[str] = []
        for inst in self.active:
            for origin in inst.origins:
                if not origin.startswith("*.") and origin not in seen:
                    seen.append(origin)
        return seen

    # ---------- i cambi dal cruscotto ----------

    @property
    def tutte(self) -> list[Installation]:
        return list(self._by_token.values())

    def _voce(self, token: str) -> dict[str, Any]:
        for voce in self._dati.get("installations", []):
            if voce.get("token") == token:
                return voce
        raise KeyError(token)

    def _salva(self) -> None:
        """Scrittura atomica, poi si rilegge: in memoria c'e' cio' che sta
        nel file, e nient'altro."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        testo = json.dumps(self._dati, indent=2, ensure_ascii=False) + "\n"
        fd, provvisorio = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(testo)
            os.replace(provvisorio, self.path)
        except BaseException:
            Path(provvisorio).unlink(missing_ok=True)
            raise
        self.load()

    @staticmethod
    def _controlla(nome: str, origini: list[str], quota: int) -> tuple[str, list[str], int]:
        nome = nome.strip()
        if not nome:
            raise InstallazioneNonValida("Serve un nome, per riconoscerla: per esempio il sito.")
        pulite = list(dict.fromkeys(controlla_origine(o) for o in origini if o.strip()))
        if not pulite:
            raise InstallazioneNonValida("Serve almeno un'origine: il sito da cui il widget parlera'.")
        if not 1 <= quota <= QUOTA_MASSIMA:
            raise InstallazioneNonValida(f"La quota è un numero di richieste al minuto, da 1 a {QUOTA_MASSIMA}.")
        return nome, pulite, quota

    def crea(self, nome: str, origini: list[str], quota: int) -> Installation:
        nome, origini, quota = self._controlla(nome, origini, quota)
        if any(i.name == nome for i in self._by_token.values()):
            raise InstallazioneNonValida(f"Un'installazione «{nome}» c'è già.")
        slug = re.sub(r"[^a-z0-9]+", "", nome.lower())[:8] or "sito"
        token = f"knobot_{slug}_{secrets.token_urlsafe(24)}"
        self._dati.setdefault("installations", []).append({
            "token": token, "name": nome, "origins": origini,
            "rate_limit_per_minute": quota, "enabled": True,
        })
        self._salva()
        return self._by_token[token]

    def cambia(self, token: str, nome: str, origini: list[str], quota: int) -> None:
        voce = self._voce(token)
        nome, origini, quota = self._controlla(nome, origini, quota)
        if any(i.name == nome and i.token != token for i in self._by_token.values()):
            raise InstallazioneNonValida(f"Un'installazione «{nome}» c'è già.")
        voce.update({"name": nome, "origins": origini, "rate_limit_per_minute": quota})
        self._salva()

    def accendi(self, token: str, acceso: bool) -> None:
        self._voce(token)["enabled"] = acceso
        self._salva()
