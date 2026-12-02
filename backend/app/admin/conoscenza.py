"""La base di conoscenza, dal cruscotto: cosa c'e' e i lavori che la aggiornano.

I lavori sono i comandi da terminale che esistono gia' (`sources sync`,
`wiki aggiorna`, `wiki check`, `wiki lint`, `wiki estimate`): il cruscotto li
lancia come processo a parte, uno alla volta, e ne mostra l'uscita riga per
riga. Non li riscrive: una sola strada per fare una cosa, provata da
terminale e da qui.

Un lavoro che cambia la wiki, finito bene, fa rileggere l'indice al servizio,
come `POST /reload`. L'uscita dell'ultimo giro di ogni lavoro resta in un file
accanto al registro delle conversazioni, per rileggerla dopo.
"""
from __future__ import annotations

import asyncio
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from ..config import ROOT


@dataclass(frozen=True)
class Lavoro:
    id: str
    titolo: str
    spiega: str
    argomenti: tuple[str, ...]
    usa_il_modello: bool = False
    cambia_la_wiki: bool = False
    # Un secondo comando, lanciato solo se il primo e' riuscito: i racconti
    # prima si mettono nella mappa, poi si distillano.
    poi: tuple[str, ...] = ()
    # Non parte finche' la mappa non e' stata corretta dopo la revisione.
    dopo_la_revisione: bool = False


LAVORI: dict[str, Lavoro] = {
    l.id: l for l in (
        Lavoro(
            "importa", "Importa dal sito",
            "Scarica dal sito le pagine nuove o cambiate e le salva come sorgenti. "
            "Non tocca la wiki e non usa il modello.",
            ("-m", "backend.app.sources", "sync"),
        ),
        Lavoro(
            "stima", "Stima del tempo",
            "Quanto durerebbe distillare le sorgenti con il modello attivo. Non scrive niente.",
            ("-m", "backend.app.wiki", "estimate"),
        ),
        Lavoro(
            "aggiorna", "Porta nella wiki ciò che è cambiato",
            "Importa dal sito, poi distilla con il modello solo le sorgenti nuove o "
            "cambiate, rigenera l'indice e controlla. Scrive senza chiedere: le pagine "
            "si rileggono con git diff nel repository del pack.",
            ("-m", "backend.app.wiki", "aggiorna", "--no-approva"),
            usa_il_modello=True, cambia_la_wiki=True,
        ),
        Lavoro(
            "controllo", "Controllo delle pagine",
            "Verifica meccanica: sezioni, collegamenti, fonti. Non usa il modello.",
            ("-m", "backend.app.wiki", "check"),
        ),
        Lavoro(
            "banco", "Il banco",
            "Esegue i casi di casi.md e quelli delle regole, e dice quali tengono. "
            "Usa il modello e non scrive niente nel pack. Dalla pagina Regole si "
            "lancia sui casi di una regola sola.",
            ("-m", "backend.app.agent", "misura"),
            usa_il_modello=True,
        ),
        Lavoro(
            "lint", "Lint",
            "Cosa nella wiki va guardato da una persona: sorgenti mai arrivate, "
            "concetti che mancano, domande rimaste senza risposta. Scrive wiki/LINT.md.",
            ("-m", "backend.app.wiki", "lint"),
        ),
    )
}


W = ("-m", "backend.app.wiki")

# Una wiki da zero: i passi in fila, come in docs/nuovo-pack.md. Stima,
# controllo e lint sono gli stessi lavori di sopra.
DA_ZERO_NUOVI: dict[str, Lavoro] = {
    l.id: l for l in (
        Lavoro(
            "zero-mappa", "La mappa",
            "Il modello legge le sorgenti e propone quali pagine deve avere la wiki: "
            "wiki/MAPPA.md. Se la mappa c'è già, la completa.",
            (*W, "map"), usa_il_modello=True,
        ),
        Lavoro(
            "zero-revisione", "La revisione della mappa",
            "Segnala cosa guardare: possibili doppioni, tipi forse sbagliati, voci che "
            "mancano. Poi la mappa si corregge e si salva qui sotto: è l'unico momento in "
            "cui una persona decide cosa ci sarà nella wiki.",
            (*W, "revisiona"),
        ),
        Lavoro(
            "zero-distilla", "La distillazione degli articoli",
            "Una sorgente alla volta, il modello scrive le pagine della mappa. È il passo lungo.",
            (*W, "ingest", "--no-approva"),
            usa_il_modello=True, cambia_la_wiki=True, dopo_la_revisione=True,
        ),
        Lavoro(
            "zero-racconti", "I racconti e le pagine istituzionali",
            "Una voce di mappa per ogni racconto o pagina istituzionale, poi una pagina per ciascuno.",
            (*W, "racconti"), poi=(*W, "ingest", "--racconti", "--no-approva"),
            usa_il_modello=True, cambia_la_wiki=True, dopo_la_revisione=True,
        ),
        Lavoro(
            "zero-comprimi", "La compressione",
            "Accorcia le sezioni oltre la lunghezza massima (pagina Chatbot, «Come cerca»).",
            (*W, "comprimi"),
            usa_il_modello=True, cambia_la_wiki=True, dopo_la_revisione=True,
        ),
        Lavoro(
            "zero-completa", "Le pagine della mappa mai nate",
            "Scrive le voci della mappa che nessuna sorgente ha riempito, dalle sorgenti che ne parlano.",
            (*W, "completa-mappa"),
            usa_il_modello=True, cambia_la_wiki=True, dopo_la_revisione=True,
        ),
        Lavoro(
            "zero-indice", "L'indice",
            "Rigenera wiki/index.md. Non usa il modello.",
            (*W, "index"), cambia_la_wiki=True,
        ),
    )
}
DA_ZERO = ("stima", "zero-mappa", "zero-revisione", "zero-distilla", "zero-racconti",
           "zero-comprimi", "zero-completa", "zero-indice", "controllo", "lint")
MAPPA_SALVATA = "mappa-salvata"


# Lavori che partono solo dalla loro pagina, con le loro scelte: la
# valutazione manda conversazioni al modello, e la sua pagina dice prima
# quante e a quale. Non hanno un pulsante fra i lavori di Conoscenza.
DALLA_SUA_PAGINA: dict[str, Lavoro] = {
    l.id: l for l in (
        Lavoro(
            "valuta", "Valuta le conversazioni",
            "Il modello giudica i turni scelti nella pagina Valutazione: risposta, citazioni, "
            "regole. Sono proposte, che una persona conferma o corregge.",
            ("-m", "backend.app.registro.valutazione"),
            usa_il_modello=True,
        ),
    )
}


def lavoro(id: str) -> Lavoro | None:
    return LAVORI.get(id) or DA_ZERO_NUOVI.get(id) or DALLA_SUA_PAGINA.get(id)


class NonAncora(RuntimeError):
    """Un passo che aspetta la revisione della mappa."""


class Occupato(RuntimeError):
    """Un lavoro sta gia' girando."""


@dataclass
class Giro:
    """Un lavoro lanciato: le righe che ha scritto finora e come e' finito."""

    lavoro: Lavoro
    partito: float = field(default_factory=time.time)
    righe: list[str] = field(default_factory=list)
    codice: int | None = None
    fermato: bool = False
    processo: asyncio.subprocess.Process | None = None

    @property
    def finito(self) -> bool:
        return self.codice is not None

    @property
    def esito(self) -> str:
        if not self.finito:
            return "in corso"
        if self.fermato:
            return "fermato"
        return "riuscito" if self.codice == 0 else "finito con errori"


class Lavori:
    """Uno alla volta, per pack. Chi guarda riceve le righe man mano."""

    def __init__(self, cartella: Path, dopo: Callable[[Lavoro], None] | None = None) -> None:
        self.cartella = cartella          # dove resta l'uscita dell'ultimo giro
        self.dopo = dopo                  # cosa fare dopo un lavoro riuscito
        self.giro: Giro | None = None
        self._nuove = asyncio.Condition()

    @property
    def occupato(self) -> bool:
        return self.giro is not None and not self.giro.finito

    async def lancia(self, id: str, ambiente: dict[str, str], altri: tuple[str, ...] = ()) -> Giro:
        """`altri` si aggiungono agli argomenti del lavoro: il banco su una
        regola sola e' il banco con `--solo` e i suoi casi."""
        lavoro_ = lavoro(id)
        if lavoro_ is None:
            raise KeyError(id)
        if self.occupato:
            raise Occupato(self.giro.lavoro.titolo)
        if lavoro_.dopo_la_revisione and not self.revisionata():
            raise NonAncora(
                "Prima la revisione della mappa: lanciala, correggi la mappa e salvala. "
                "La distillazione scrive le pagine che la mappa dice."
            )
        giro = Giro(lavoro_)
        self.giro = giro
        giro.processo = await self._avvia((*lavoro_.argomenti, *altri), ambiente)
        asyncio.get_running_loop().create_task(self._segui(giro, ambiente))
        return giro

    @staticmethod
    async def _avvia(argomenti: tuple[str, ...], ambiente: dict[str, str]) -> asyncio.subprocess.Process:
        return await asyncio.create_subprocess_exec(
            sys.executable, *argomenti,
            cwd=ROOT, env=ambiente,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            # Un gruppo suo: fermarlo ferma anche i processi che lancia.
            start_new_session=True,
        )

    async def _leggi(self, giro: Giro) -> int:
        assert giro.processo and giro.processo.stdout
        async for grezza in giro.processo.stdout:
            await self._aggiungi(giro, grezza.decode(errors="replace").rstrip("\n"))
        return await giro.processo.wait()

    async def _segui(self, giro: Giro, ambiente: dict[str, str] | None = None) -> None:
        codice = await self._leggi(giro)
        if codice == 0 and giro.lavoro.poi and not giro.fermato:
            await self._aggiungi(giro, f"--- poi: {' '.join(giro.lavoro.poi[2:])}")
            giro.processo = await self._avvia(giro.lavoro.poi, ambiente or dict(os.environ))
            codice = await self._leggi(giro)
        giro.codice = codice
        self._conserva(giro)
        if giro.codice == 0 and not giro.fermato and self.dopo:
            try:
                self.dopo(giro.lavoro)
            except Exception as exc:  # noqa: BLE001 - il lavoro e' finito comunque
                await self._aggiungi(giro, f"(la rilettura della wiki non e' riuscita: {exc})")
        async with self._nuove:
            self._nuove.notify_all()

    async def _aggiungi(self, giro: Giro, riga: str) -> None:
        giro.righe.append(riga)
        async with self._nuove:
            self._nuove.notify_all()

    def ferma(self) -> bool:
        if not self.occupato or not self.giro.processo:
            return False
        self.giro.fermato = True
        try:
            os.killpg(self.giro.processo.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        return True

    async def segui(self) -> AsyncIterator[dict[str, Any]]:
        """Le righe del giro corrente dall'inizio, poi quelle nuove, poi la fine."""
        giro = self.giro
        if giro is None:
            return
        letto = 0
        while True:
            while letto < len(giro.righe):
                yield {"type": "riga", "testo": giro.righe[letto]}
                letto += 1
            if giro.finito:
                yield {"type": "fine", "esito": giro.esito, "codice": giro.codice,
                       "secondi": round(time.time() - giro.partito, 1)}
                return
            async with self._nuove:
                if letto >= len(giro.righe) and not giro.finito:
                    await self._nuove.wait()

    # ---------- l'ultimo giro di ogni lavoro ----------

    def _file(self, id: str) -> Path:
        return self.cartella / f"{id}.txt"

    def _conserva(self, giro: Giro) -> None:
        self.cartella.mkdir(parents=True, exist_ok=True)
        quando = datetime.fromtimestamp(giro.partito, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        testa = f"{quando} · {giro.esito}\n"
        self._file(giro.lavoro.id).write_text(testa + "\n".join(giro.righe) + "\n", encoding="utf-8")

    def riuscito(self, id: str) -> float:
        """Quando e' finito bene l'ultimo giro di un lavoro; 0 se mai, o se e' fallito."""
        file = self._file(id)
        if not file.is_file():
            return 0.0
        testa = file.read_text(encoding="utf-8").partition("\n")[0]
        return file.stat().st_mtime if testa.endswith("· riuscito") else 0.0

    def mappa_salvata(self) -> None:
        self.cartella.mkdir(parents=True, exist_ok=True)
        self._file(MAPPA_SALVATA).write_text(datetime.now(timezone.utc).isoformat() + "\n")

    def revisionata(self) -> bool:
        """La mappa e' stata salvata dopo l'ultima revisione, e la revisione
        dopo l'ultima mappa proposta dal modello."""
        file = self._file(MAPPA_SALVATA)
        salvata = file.stat().st_mtime if file.is_file() else 0.0
        revisione = self.riuscito("zero-revisione")
        return bool(revisione) and salvata >= revisione >= self.riuscito("zero-mappa")

    def ultimo(self, id: str) -> tuple[str, str] | None:
        """(intestazione, uscita) dell'ultimo giro di un lavoro, se c'e' stato."""
        file = self._file(id)
        if not file.is_file():
            return None
        testa, _, resto = file.read_text(encoding="utf-8").partition("\n")
        return testa, resto


def ambiente(pack: Path, profilo: str, profilo_wiki: str = "") -> dict[str, str]:
    """L'ambiente del processo: lo stesso pack e gli stessi profili del
    servizio, quello del chatbot e quello della wiki."""
    env = dict(os.environ)
    env["PACK_DIR"] = str(pack)
    if profilo:
        env["MODELLO"] = profilo
    if profilo_wiki:
        env["MODELLO_WIKI"] = profilo_wiki
    env["PYTHONUNBUFFERED"] = "1"
    return env


def riepilogo(pack: Path, stato: Any) -> dict[str, Any]:
    """Cosa c'e' nella base di conoscenza, senza aprire un file per volta."""
    import json

    sorgenti_cfg = json.loads((pack / "sources.json").read_text(encoding="utf-8")) \
        if (pack / "sources.json").is_file() else {}
    cartella = pack / sorgenti_cfg.get("output_dir", "wiki/sources")
    file = [f for f in cartella.glob("*.md") if f.name != "INDEX.md"] if cartella.is_dir() else []
    indice_sorgenti = cartella / "INDEX.md"
    indice = getattr(stato, "indice", None)
    lint = pack / "wiki" / "LINT.md"

    def quando(p: Path) -> str:
        return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") \
            if p.is_file() else ""

    return {
        "sito": sorgenti_cfg.get("site", ""),
        "sorgenti": len(file),
        "importate": quando(indice_sorgenti),
        "pagine": len(indice.pagine) if indice else 0,
        "sezioni": len(indice.argomenti) if indice else 0,
        "separate": len(indice.separate) if indice else 0,
        "lint": quando(lint),
        "lint_testo": lint.read_text(encoding="utf-8") if lint.is_file() else "",
        "ultimi": ultimi_articoli(cartella, pack / "wiki"),
    }


ULTIMI = 5


def ultimi_articoli(cartella: Path, wiki: Path, quanti: int = ULTIMI) -> list[dict[str, Any]]:
    """Gli articoli piu' recenti fra le sorgenti, per data di pubblicazione,
    e se sono gia' nella wiki: dopo un aggiornamento si vede subito se
    l'articolo nuovo c'e'.

    «Nella wiki» e' cio' che la distillazione ha segnato come fatto. Un
    articolo importato e non ancora distillato e' una risposta che il
    chatbot non sa ancora dare.
    """
    import json

    from ..sources.store import SourceStore
    from ..wiki.ingest import STATO

    if not cartella.is_dir():
        return []
    stato = wiki / STATO
    fatte = set(json.loads(stato.read_text(encoding="utf-8")).get("fatte", [])) if stato.is_file() else set()
    articoli = [
        {
            "data": str(dati["pubblicato"]),
            "titolo": str(dati.get("titolo") or path.stem),
            "url": str(dati.get("url", "")),
            "nella_wiki": str(dati.get("slug", path.stem)) in fatte,
        }
        for path, dati in SourceStore(cartella).all_frontmatter()
        if dati.get("pubblicato")
    ]
    return sorted(articoli, key=lambda a: a["data"], reverse=True)[:quanti]
