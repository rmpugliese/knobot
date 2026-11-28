"""Compressione delle sezioni troppo lunghe.

Una pagina raccoglie decine di fonti nel tempo. Se ogni fonte aggiunge un
paragrafo senza che nulla venga tolto, dopo venti fonti la pagina e'
illeggibile proprio per chi ha bisogno di capire in fretta — e il suo testo
entra nel contesto a ogni aggiornamento successivo, quindi il costo cresce con
la lunghezza.

E' un lavoro locale: una sezione alla volta, senza vedere il resto della wiki.
E' la forma in cui un modello piccolo lavora bene; e' l'opposto del compito
globale su centinaia di voci, che invece collassa.

La verifica non e' un giudizio di qualita', che un programma non puo' dare.
E' un invariante: **l'insieme delle fonti citate non cambia**. Perdere una
citazione significa trasformare un fatto verificabile in un'affermazione
scritta da un modello, che e' esattamente cio' che questa wiki esiste per
evitare. Se l'invariante non regge, si tiene il testo originale.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .collegamenti import prosa
from .config import WikiConfig
from .page import Page
from .prompts import COMPRESSIONE_SISTEMA, COMPRESSIONE_UTENTE, OPERA_NEUTRA

# La citazione come compare nel testo: ([Titolo](indirizzo), anno)
CITAZIONE = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
WIKILINK = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)\]\]")

# Sotto questa misura un blocco e' un inciso, non un'affermazione da citare.
BLOCCO_MINIMO = 120


@dataclass
class Esito:
    pagina: str
    sezione: str
    prima: int
    dopo: int
    motivo: str = ""
    ancora_oltre: bool = False

    @property
    def riuscita(self) -> bool:
        return not self.motivo


def fonti_citate(testo: str) -> set[str]:
    return {u for _, u in CITAZIONE.findall(testo)}


def blocchi_senza_citazione(testo: str) -> list[str]:
    """I paragrafi e le voci di elenco che affermano qualcosa senza citarlo.

    Il conto delle fonti distinte non basta come garanzia. Una sezione che
    cita la stessa fonte nove volte, una per affermazione, puo' essere
    riscritta citandola una volta sola in apertura: l'insieme delle fonti non
    cambia, eppure otto affermazioni restano senza il loro collegamento, e
    l'agente che le servira' a un paziente non avra' nulla da mostrargli.

    Una riga che introduce un elenco — «La ricerca ha esplorato diverse
    sostanze:» — non afferma nulla, e infatti non porta citazioni.
    """
    fuori = []
    for riga in testo.splitlines():
        blocco = riga.strip().lstrip("*-• ").strip()
        if len(blocco) < BLOCCO_MINIMO or blocco.endswith(":"):
            continue
        if not CITAZIONE.search(blocco):
            fuori.append(blocco)
    return fuori


def verifica(originale: str, nuovo: str) -> str:
    """Il motivo del rifiuto, o stringa vuota se il testo si puo' accettare.

    Non giudica la scrittura: verifica l'invariante. Perdere una citazione
    significa trasformare un fatto verificabile in un'affermazione scritta da
    un modello, che e' cio' che questa wiki esiste per evitare.
    """
    if not nuovo.strip():
        return "risposta vuota"

    prima, dopo = fonti_citate(originale), fonti_citate(nuovo)
    perse = prima - dopo
    if perse:
        return f"{len(perse)} fonti perse: {', '.join(sorted(perse))[:120]}"
    inventate = dopo - prima
    if inventate:
        # Un indirizzo che non c'era prima, il modello se l'e' inventato.
        return f"{len(inventate)} indirizzi inventati: {', '.join(sorted(inventate))[:120]}"

    rimandi_persi = set(WIKILINK.findall(originale)) - set(WIKILINK.findall(nuovo))
    if rimandi_persi:
        return f"rimandi persi: {', '.join(sorted(rimandi_persi))}"

    scoperti = blocchi_senza_citazione(nuovo)
    if len(scoperti) > len(blocchi_senza_citazione(originale)):
        return (f"{len(scoperti)} affermazioni rimaste senza citazione: "
                f"«{scoperti[0][:70]}...»")

    if len(nuovo) >= len(originale):
        return "non piu' corta dell'originale"
    return ""


def comprimi_sezione(
    page: Page, titolo: str, wiki: WikiConfig, completa, tentativi: int = 3
) -> Esito | None:
    """Comprime una sezione, ripartendo dal testo gia' accorciato se serve.

    Le sezioni peggiori sono tre volte oltre la misura, e nessun modello le
    dimezza due volte in una passata sola. Ogni passata che accorcia senza
    perdere fonti e' guadagnata: si tiene e si riparte da li'. Una sezione che
    resta sopra il limite ma e' scesa da 4.400 a 1.600 caratteri e' comunque
    una pagina piu' leggibile, e l'avviso continua a dire la verita'.
    """
    sezione = page.section(titolo)
    if sezione is None:
        return None
    originale = sezione.corpo
    limite = wiki.caratteri_max_sezione
    corrente = originale
    ultimo_motivo = ""

    for _ in range(tentativi):
        fonti = "\n".join(
            f"([{t}]({u}), ...)" for t, u in
            dict.fromkeys(CITAZIONE.findall(corrente))
        ) or "(nessuna)"

        risposta = completa(
            COMPRESSIONE_SISTEMA.format(
                limite=limite, opera=wiki.redazione.opera or OPERA_NEUTRA
            ),
            COMPRESSIONE_UTENTE.format(
                titolo=titolo, pagina=page.nome, attuale=len(corrente),
                limite=limite, fonti=fonti, testo=corrente,
            ),
        ).strip()

        ultimo_motivo = verifica(corrente, risposta)
        if ultimo_motivo:
            break
        corrente = risposta
        if len(prosa(corrente)) <= limite:
            ultimo_motivo = ""
            break

    if corrente == originale:
        return Esito(page.slug, titolo, len(originale), len(originale),
                     ultimo_motivo or "nessun accorciamento")

    sezione.corpo = corrente
    oltre = len(prosa(corrente)) > limite
    return Esito(
        page.slug, titolo, len(originale), len(corrente),
        motivo="", ancora_oltre=oltre,
    )


def sezioni_lunghe(page: Page, wiki: WikiConfig) -> list[str]:
    esenti = {t.lower() for t in wiki.sezioni_senza_limite}
    return [
        s.titolo for s in page.sezioni
        if s.titolo.lower() not in esenti
        and len(prosa(s.corpo)) > wiki.caratteri_max_sezione
    ]
