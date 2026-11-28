"""I campi del modulo di un'azione.

Cinque ci sono sempre, e li aggiunge il motore: senza un nome, un indirizzo,
un oggetto, un messaggio e un consenso non si puo' rispondere a nessuno. Gli
altri li dichiara il pack, e si aggiungono dal cruscotto.

Il modello puo' proporre solo i campi che lo dicono (`dal_modello`): oggetto e
messaggio, che riassume dalla conversazione. Nome e indirizzo li scrive la
persona: un modello che trascrive un indirizzo lo puo' storpiare, e ce se ne
accorge quando la risposta non arriva.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

TIPI = ("testo", "testo_lungo", "email", "telefono", "scelta", "casella")


@dataclass(frozen=True)
class Campo:
    nome: str
    etichetta: str
    tipo: str = "testo"
    obbligatorio: bool = False
    opzioni: tuple[str, ...] = ()
    dal_modello: bool = False
    minimo: bool = False      # uno dei cinque del motore: non si toglie
    massimo: int = 0          # caratteri; 0 = la misura del tipo

    def per_il_widget(self) -> dict[str, Any]:
        d = asdict(self)
        d["opzioni"] = list(self.opzioni)
        return d


MINIMI: tuple[Campo, ...] = (
    Campo("nome", "Il tuo nome", "testo", True, minimo=True, massimo=120),
    Campo("email", "La tua email, per risponderti", "email", True, minimo=True, massimo=254),
    Campo("oggetto", "Oggetto", "testo", True, dal_modello=True, minimo=True, massimo=150),
    Campo("messaggio", "Il messaggio", "testo_lungo", True, dal_modello=True, minimo=True, massimo=4000),
)
# Il consenso chiude il modulo: viene dopo i campi del pack.
CONSENSO = Campo("consenso", "Acconsento all'uso di questi dati per ricevere una risposta",
                 "casella", True, minimo=True)
NOMI_MINIMI = frozenset(c.nome for c in (*MINIMI, CONSENSO))


def dal_pack(voce: dict[str, Any]) -> Campo:
    return Campo(
        nome=str(voce.get("nome", "")).strip(),
        etichetta=str(voce.get("etichetta", "") or voce.get("nome", "")).strip(),
        tipo=str(voce.get("tipo", "testo")),
        obbligatorio=bool(voce.get("obbligatorio", False)),
        opzioni=tuple(str(o) for o in voce.get("opzioni", ()) or ()),
        dal_modello=bool(voce.get("dal_modello", False)),
        massimo=int(voce.get("massimo", 0) or 0),
    )


def schema(campi_del_pack: list[dict[str, Any]] | None) -> tuple[Campo, ...]:
    """I campi del modulo: i minimi, quelli del pack nell'ordine dichiarato,
    e il consenso in fondo. Un campo del pack che riusa un nome minimo si
    scarta: lo segnala il controllo del pack."""
    propri = [
        c for c in (dal_pack(v) for v in campi_del_pack or [])
        if c.nome and c.nome not in NOMI_MINIMI
    ]
    return (*MINIMI, *propri, CONSENSO)


def problemi(campi_del_pack: list[dict[str, Any]] | None) -> list[str]:
    """Cosa non torna nei campi dichiarati dal pack."""
    fuori: list[str] = []
    visti: set[str] = set()
    for i, voce in enumerate(campi_del_pack or []):
        c = dal_pack(voce)
        dove = f"campo {c.nome or i}"
        if not c.nome:
            fuori.append(f"campo {i}: manca il nome")
            continue
        if c.nome in NOMI_MINIMI:
            fuori.append(f"{dove}: «{c.nome}» c'è già fra i campi del motore")
        if c.nome in visti:
            fuori.append(f"{dove}: il nome è ripetuto")
        visti.add(c.nome)
        if c.tipo not in TIPI:
            fuori.append(f"{dove}: il tipo «{c.tipo}» non esiste (sono {', '.join(TIPI)})")
        if c.tipo == "scelta" and not c.opzioni:
            fuori.append(f"{dove}: una scelta vuole le sue opzioni")
    return fuori
