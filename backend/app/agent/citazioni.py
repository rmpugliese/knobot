"""Verifica che una risposta citi ciò che l'agente ha davvero letto.

La Fase 3 ha messo 1.180 collegamenti nelle pagine perche' una persona potesse
andare a verificare. Se l'agente risponde senza passarli, quel lavoro non
raggiunge nessuno.

Due obblighi, e il secondo e' quello che conta:

1. una risposta che si appoggia alla wiki porta almeno un collegamento;
2. ogni collegamento che compare nella risposta deve esistere in una pagina
   che l'agente ha letto in questo turno.

Il primo da solo si soddisfa anche citando a caso. Il secondo no: un indirizzo
che l'agente non ha letto da nessuna parte se l'e' inventato, e un indirizzo
inventato e' peggio di nessun indirizzo, perche' ha l'aspetto della prova.

Perche' qui e non solo nel prompt: la Fase 3 ha insegnato la stessa lezione
cinque volte — ogni dato che il modello deve ricordarsi da solo, prima o poi
lo sbaglia. Ha storpiato slug, tipi, indirizzi, ha saltato sezioni
obbligatorie. Un obbligo di citazione affidato alla sua buona volonta' e' un
obbligo che regge finche' non serve.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

COLLEGAMENTO = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")
# Un indirizzo scritto nudo, senza la forma markdown: vale come citazione se
# e' vero, e va verificato allo stesso modo.
NUDO = re.compile(r"(?<!\()\bhttps?://[^\s)\]]+")

# Sotto questa misura una risposta senza fonti non afferma nulla: e' un
# saluto, una richiesta di chiarimento, o un rifiuto — «su questo non abbiamo
# nulla», «il dosaggio lo stabilisce il tuo medico». Pretendere una citazione
# li' rifiutava risposte corrette: sul protocollo Stupp la wiki non ha una
# pagina dedicata, dirlo e' l'unica risposta onesta, e non c'e' niente da
# citare. Sopra la misura, una risposta e' un'affermazione e va ancorata.
CONVERSAZIONE = 400


@dataclass(frozen=True)
class Esito:
    motivo: str = ""
    inventati: tuple[str, ...] = ()

    @property
    def valida(self) -> bool:
        return not self.motivo


def collegamenti_in(testo: str) -> set[str]:
    trovati = set(COLLEGAMENTO.findall(testo))
    for match in NUDO.finditer(COLLEGAMENTO.sub("", testo)):
        trovati.add(match.group(0).rstrip(".,;:"))
    return trovati


def verifica(risposta: str, leciti: set[str], ha_letto: bool) -> Esito:
    """`leciti` sono i collegamenti contenuti nelle pagine lette nel turno."""
    testo = risposta.strip()
    citati = collegamenti_in(testo)

    inventati = sorted(citati - leciti)
    if inventati:
        return Esito(
            motivo=(
                "hai citato indirizzi che non compaiono in nessuna pagina che "
                "hai letto: " + ", ".join(inventati[:3])
            ),
            inventati=tuple(inventati),
        )

    if citati:
        return Esito()

    if len(testo) > CONVERSAZIONE and ha_letto:
        return Esito(
            motivo="hai consultato la wiki ma non hai citato nessuna pagina"
        )

    if len(testo) > CONVERSAZIONE:
        # Nessuno strumento chiamato e una risposta lunga: sta rispondendo a
        # memoria, ed e' esattamente cio' che questo sistema non deve fare.
        return Esito(
            motivo=(
                "hai risposto senza consultare la wiki. Cerca prima, e cita "
                "le pagine che leggi"
            )
        )

    return Esito()


def ripara(
    risposta: str, pagine: list, sorgenti, site: str
) -> tuple[str, list[str]]:
    """Corregge gli indirizzi sbagliati di poco, invece di buttare la risposta.

    Il modello conosce lo slug della pagina che ha letto e da quello costruisce
    un indirizzo plausibile: per «la-storia-di-emanuele» scrive
    `/la-storia-di-emanuele/`, mentre l'articolo vero sta su `/emanuele/`.
    E' lo stesso difetto della Fase 3 — un dato che il codice possiede e che il
    modello ricostruisce a memoria — e ha la stessa cura: si ripara.

    La riparazione e' ristretta alle fonti delle pagine effettivamente lette.
    Senza quel vincolo il modello potrebbe farsi correggere un indirizzo verso
    un articolo che non ha mai aperto, che e' il difetto che stiamo evitando.
    """
    from ..wiki.collegamenti import Riparatore

    schede = []
    for page in pagine:
        for slug in page.fonti:
            path = sorgenti.dir / f"{slug}.md"
            dati = sorgenti.read_frontmatter(path) if path.exists() else None
            if dati:
                schede.append(
                    {
                        "slug": str(dati.get("slug", slug)),
                        "url": str(dati.get("url", "")),
                        "titolo": str(dati.get("titolo", "")),
                    }
                )
    if not schede:
        return risposta, []

    riparatore = Riparatore(schede, site)
    nuovo, fatte, _ = riparatore.ripara_testo(risposta, "(risposta)")
    return nuovo, [f.prima for f in fatte]
