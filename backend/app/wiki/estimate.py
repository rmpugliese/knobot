"""Stima del volume prima di spendere tempo.

Non si avvia una distillazione da centinaia di migliaia di parole al buio: su
un modello locale il prezzo si paga in ore di macchina, e vale la pena sapere
quante prima di cominciare.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..sources.store import SourceStore

# Rapporto parole/token misurato a spanne sull'italiano: e' una stima
# dichiarata tale, non un conteggio. Un conteggio vero richiederebbe il
# tokenizzatore del modello, che qui non abbiamo.
TOKEN_PER_PAROLA = 1.4

# Misurati su google/gemma-4-26b-a4b in LM Studio, 32k di contesto.
TOKEN_AL_SECONDO = 54.0
TOKEN_PRODOTTI_PER_SORGENTE = 3000
TOKEN_LETTI_PER_SORGENTE = 12000


@dataclass
class Estimate:
    sorgenti: int
    parole: int
    token_sorgenti: int
    token_letti: int
    token_prodotti: int
    secondi: float

    @property
    def ore(self) -> float:
        return self.secondi / 3600

    def render(self) -> str:
        return "\n".join(
            [
                f"Sorgenti da distillare: {self.sorgenti}",
                f"Parole:                 {self.parole:,}",
                f"Token delle sorgenti:   ~{self.token_sorgenti:,}",
                "",
                f"Token letti (stima):    ~{self.token_letti:,}",
                f"Token prodotti (stima): ~{self.token_prodotti:,}",
                "",
                f"Tempo stimato:          ~{self.ore:.1f} ore"
                f"  ({self.secondi / 60:.0f} minuti)",
                "",
                "Stima approssimativa: il rapporto parole/token e la velocita' del",
                "modello sono misure a spanne, non un conteggio esatto.",
            ]
        )


def estimate(store: SourceStore, nature: tuple[str, ...] = ("divulgativo",)) -> Estimate:
    righe = [
        (path, dati)
        for path, dati in store.all_frontmatter()
        if not nature or dati.get("natura") in nature
    ]
    parole = sum(int(d.get("parole", 0)) for _, d in righe)
    n = len(righe)
    return Estimate(
        sorgenti=n,
        parole=parole,
        token_sorgenti=int(parole * TOKEN_PER_PAROLA),
        token_letti=n * TOKEN_LETTI_PER_SORGENTE,
        token_prodotti=n * TOKEN_PRODOTTI_PER_SORGENTE,
        secondi=n * TOKEN_PRODOTTI_PER_SORGENTE / TOKEN_AL_SECONDO,
    )
