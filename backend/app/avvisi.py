"""Cosa manca agli avvisi del chatbot: avvertenza, modelli, privacy.

Chi scrive al chatbot deve sapere che parla con un'intelligenza artificiale,
che puo' sbagliare, dove girano i modelli e cosa succede a cio' che scrive.
I testi li scrive chi gestisce il chatbot; qui si guarda solo se ci sono.

Non e' un problema di forma del pack: un chatbot in prova si carica e
risponde anche senza, e un testo vuoto si deve poter salvare. Si dice nella
Home del cruscotto e nel controllo del pack, come cosa da fare prima di
pubblicare. Le parti ancora fra [[ e ]] le dice gia' l'elenco di cio' che
resta da riempire.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import ProfiloMancante, Settings, dove_girano
from .wiki.config import WikiConfig

AVVISI = "/admin/chatbot#avvisi"


@dataclass(frozen=True)
class Mancanza:
    testo: str
    link: str       # la pagina del cruscotto che lo sistema


def mancanti(wiki: WikiConfig, config: Settings) -> list[Mancanza]:
    fuori: list[Mancanza] = []
    if not wiki.avvertenza:
        fuori.append(Mancanza("l'avvertenza è vuota: chi scrive non sa che parla con "
                              "un'intelligenza artificiale che può sbagliare", AVVISI))
    if not wiki.informazioni.get("privacy"):
        fuori.append(Mancanza("l'informativa breve è vuota: chi scrive non sa cosa succede "
                              "a ciò che scrive", AVVISI))
    if not wiki.informazioni.get("privacy_link"):
        fuori.append(Mancanza("manca il collegamento all'informativa completa del sito", AVVISI))
    try:
        modelli = dove_girano(config)
    except ProfiloMancante as exc:
        return fuori + [Mancanza(f"il profilo del modello non si legge: {exc}", "/admin/modello")]
    for m in modelli:
        chi = "del chatbot" if m["uso"] == "chatbot" else "della wiki e della valutazione"
        if not m["profilo"]:
            fuori.append(Mancanza(f"il modello {chi} non ha un profilo: non si sa dove gira",
                                  "/admin/modello"))
        elif not (m["fornitore"] and m["paese"]):
            fuori.append(Mancanza(f"il profilo {m['profilo']}, il modello {chi}, non dice chi lo fa "
                                  f"girare e in quale paese", f"/admin/modello#{m['profilo']}"))
    return fuori
