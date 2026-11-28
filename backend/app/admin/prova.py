"""La domanda di prova del cruscotto: un turno vero, guardato da dentro.

Gira con lo stesso agente dei siti, ma la traccia raccoglie anche cio' che un
turno vero non tiene: il prompt composto mandato al modello e ogni stesura
prima della verifica. Alla fine di ogni passo arriva un evento `dettaglio`
con cio' che quel passo ha visto e prodotto; alla fine del turno un evento
`traccia` con i tempi e i totali.

La prova non scrive nel registro delle conversazioni: chi prova un prompt non
e' una persona che chiede, e il lint cercherebbe fra le sue domande quelle
rimaste senza risposta.
"""
from __future__ import annotations

from typing import Any, AsyncIterator

from ..agent.loop import Agent, Traccia

PASSI = {
    "lingua": "La traduzione della domanda",
    "scelta": "La scelta dello strumento",
    "wiki": "La ricerca nella documentazione",
    "risposta": "La scrittura della risposta",
    "verifica": "La verifica delle citazioni",
    "rimedio": "La correzione",
}


def testo_del_prompt(messaggi: list[dict[str, Any]]) -> str:
    """I messaggi mandati al modello, uno dopo l'altro, con il loro ruolo."""
    ruoli = {"system": "SISTEMA", "user": "UTENTE", "assistant": "ASSISTENTE"}
    return "\n\n".join(
        f"──── {ruoli.get(m.get('role', ''), m.get('role', ''))} ────\n{m.get('content') or ''}"
        for m in messaggi
    )


def dettaglio(passo: str, ok: bool, traccia: Traccia) -> list[tuple[str, str]]:
    """Cosa e' entrato e cosa e' uscito da un passo appena finito."""
    if passo == "lingua":
        return [("Cercata con", traccia.tradotta)]
    if passo == "scelta":
        return [("Il modello ha scritto", traccia.scelta or "(niente)")]
    if passo == "wiki":
        return [("Pagine trovate", "\n".join(traccia.pagine_recuperate) or "(nessuna)")]
    if passo == "risposta":
        return [("Il prompt composto", testo_del_prompt(traccia.prompt))]
    if passo == "rimedio":
        return [("Cosa si è chiesto di correggere", traccia.motivi[-1] if traccia.motivi else "")]
    if passo == "verifica":
        # La stesura si vede qui: e' quella che la verifica ha appena letto,
        # gia' con le citazioni riparate.
        voci = [("La stesura controllata", traccia.stesure[-1])] if traccia.stesure else []
        if ok:
            voci.append(("Esito", "Le citazioni sono fra quelle consegnate: la risposta passa."))
        else:
            voci.append(("Scartata", traccia.motivi[-1] if traccia.motivi else ""))
        return voci
    # Uno strumento: il nome qualificato server__strumento.
    if traccia.risultati and ok:
        return [("Il risultato ridotto", traccia.risultati[-1])]
    return [("Il risultato", "Lo strumento non ha risposto.")]


def riassunto(traccia: Traccia) -> dict[str, Any]:
    return {
        "type": "traccia",
        "tempi": traccia.tempi,
        "lingua": traccia.lingua,
        "strumenti": traccia.strumenti,
        "pagine": traccia.pagine_recuperate,
        "rimedi": traccia.rimedi,
        "ripiego": traccia.ripiego,
        "caratteri_in": traccia.caratteri_in,
        "caratteri_out": traccia.caratteri_out,
        "primo_token_s": traccia.primo_token_s,
    }


async def prova(agente: Agent, domanda: str) -> AsyncIterator[dict[str, Any]]:
    """Il turno, con un `dettaglio` dopo ogni passo e la `traccia` in fondo."""
    traccia = Traccia(dettagli=True)
    async for evento in agente.run([{"role": "user", "content": domanda}], traccia):
        yield evento
        if evento.get("type") == "tool_end":
            passo = str(evento.get("tool", ""))
            yield {
                "type": "dettaglio",
                "tool": passo,
                "voci": [
                    {"titolo": t, "testo": x}
                    for t, x in dettaglio(passo, bool(evento.get("ok")), traccia)
                ],
            }
    yield riassunto(traccia)
