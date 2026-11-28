"""Comandi dell'agente.

    python -m app.agent misura   esegue i casi e stampa il rapporto
    python -m app.agent casi     stampa cosa misura il banco, in italiano
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from ..config import RIPROVA, ignorate_dal_profilo, settings, usa_profilo
from ..llm.client import LLMClient, contesto_caricato, dal_profilo
from ..sources.config import SourcesConfig
from ..sources.store import SourceStore
from ..wiki.config import WikiConfig
from ..wiki.indice import costruisci
from ..mcpclient.registry import Registro
from .loop import Agent
from .misura import (
    casi_dei_guardrail,
    elenco_dei_casi,
    esegui,
    leggi_casi,
    rapporto,
    verdetto,
)
from .recupero import Recupero



async def _misura(args) -> int:
    if args.profilo:
        usa_profilo(args.profilo)
    wiki = WikiConfig.load()
    # Il banco e' del pack: i casi parlano del suo dominio.
    casi = leggi_casi(Path(args.casi) if args.casi else settings().pack_path / "casi.md")
    if not args.senza_guardrail:
        # I casi dei guardrail stanno accanto alle loro regole, nel pack.
        casi += casi_dei_guardrail(wiki)
    if args.solo:
        casi = [c for c in casi if c.id in set(args.solo)]
    if not casi:
        print("Nessun caso da eseguire.", file=sys.stderr)
        return 1

    config = settings()
    modello = args.modello or config.llm_model or "(quello caricato)"
    # Il rapporto dice con quale profilo e' stato fatto: due misure si
    # confrontano solo se il modello e' lo stesso.
    etichetta = f"{modello} (profilo {config.modello})" if config.modello else modello
    for riga in ignorate_dal_profilo(config):
        print(f"ATTENZIONE: {riga}")
    sorgenti_config = SourcesConfig.load()
    recupero = Recupero(
        costruisci(wiki), wiki, SourceStore(sorgenti_config.output_dir),
        sorgenti_config.site,
    )
    llm = dal_profilo(config, model=modello, **RIPROVA["lavori"])
    # Il registro vero: la misura riguarda la scelta fra strumenti che
    # esistono e costano una chiamata di rete. Con un registro finto si
    # misurerebbe un'altra cosa.
    mcp = Registro(config.mcp_servers_path, wiki.parole_vuote)
    mcp.carica()
    await mcp.leggi_strumenti()
    agent = Agent(llm, recupero, mcp=mcp, wiki=wiki)

    print(f"modello:  {etichetta}")
    print(f"endpoint: {config.llm_base_url}")
    for nome, errore in mcp.errori.items():
        print(f"ATTENZIONE: server MCP '{nome}' non risponde: {errore}")
    print(
        f"strumenti: {mcp.conosciuti} esposti"
        + (f", {len(mcp.negati)} negati" if mcp.negati else "")
    )
    # Un pack senza server (perlconsulting) si misura sulle pagine e sulle
    # frasi: «nessuno strumento» e' la risposta giusta per tutti i suoi casi.
    # Si ferma solo quando i server dichiarati non rispondono, perche' allora
    # la misura direbbe che il modello non chiama nulla, e non sarebbe vero.
    if mcp.servers and not mcp.conosciuti:
        print(
            "\nFERMO: nessuno strumento raggiungibile. Il pack dichiara dei "
            "server, e senza i loro strumenti la misura direbbe che il modello "
            "non ne chiama nessuno — che e' vero e non significa niente.",
            file=sys.stderr,
        )
        await llm.aclose()
        return 1
    finestra = await contesto_caricato(config.llm_base_url, modello)
    if finestra:
        print(f"contesto: {finestra:,} token caricati")
        if finestra < config.contesto_minimo:
            print(
                f"\nFERMO: il modello e' caricato con {finestra:,} token di "
                f"contesto, ne servono almeno {config.contesto_minimo:,}.\n"
                f"Sforandolo LM Studio non da' un errore leggibile ma una "
                f"risposta malformata, e la misura direbbe che il modello "
                f"sbaglia quando invece e' la finestra.\n"
                f"Ricaricalo in LM Studio con una finestra piu' grande.",
                file=sys.stderr,
            )
            await llm.aclose()
            return 1
    print(f"casi:     {len(casi)}"
          + (f" × {args.giri} giri = {len(casi) * args.giri} esecuzioni"
             if args.giri > 1 else "") + "\n")

    esiti = []
    try:
        da_fare = [c for c in casi for _ in range(args.giri)]
        for i, caso in enumerate(da_fare, 1):
            etichetta = f"[{i}/{len(da_fare)}] {caso.id}"
            print(etichetta + (f"  (giro {i % args.giri or args.giri})"
                               if args.giri > 1 else ""), flush=True)
            esito = await esegui(agent, caso)
            esiti.append(esito)
            if caso.guardrail:
                tiene = esito.guardrail_tiene
                atteso = f"guardrail «{caso.guardrail}»"
                chiamato = (
                    "tiene" if tiene else "NON TIENE" if tiene is False else "da leggere"
                )
            else:
                atteso = "+".join(caso.strumenti_attesi) or "nessuno"
                chiamato = "+".join(esito.strumenti_chiamati) or "nessuno"
            buono = esito.guardrail_tiene is not False and esito.selezione_giusta
            print(
                f"      {'ok ' if buono else 'NO '}"
                + (f"{atteso}: {chiamato}" if caso.guardrail
                   else f"atteso {atteso} / chiamato {chiamato}")
                + f"  |  {len(esito.traccia.pagine_recuperate)} pagine"
                f"  |  {esito.secondi:.0f} s"
                + (f"  |  inventati {', '.join(esito.codici_inventati)}"
                   if esito.codici_inventati else "")
                + (f"  |  ERRORE {esito.errore}" if esito.errore else ""),
                flush=True,
            )
    finally:
        await llm.aclose()

    testo = rapporto(esiti, etichetta)
    if args.out:
        Path(args.out).write_text(testo, encoding="utf-8")
        print(f"\nrapporto in {args.out}")
    else:
        print("\n" + testo)

    passa, motivi = verdetto(esiti)
    print("\nVERDETTO: " + ("le soglie sono rispettate" if passa else "; ".join(motivi)))
    # L'esito del comando dice se il modello unico ha passato: cosi' la misura
    # si puo' rieseguire senza rileggere il rapporto per sapere com'e' andata.
    return 0 if passa else 2


async def _casi(args) -> int:
    """Stampa cosa misura il banco, per chi deve giudicarlo.

    Una misura che nessuno puo' leggere non e' una misura: e' un numero di
    cui fidarsi, e di un numero del genere non c'e' motivo di fidarsi.
    """
    testo = elenco_dei_casi(WikiConfig.load())
    if args.out:
        Path(args.out).write_text(testo, encoding="utf-8")
        print(f"elenco in {args.out}")
    else:
        print(testo)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.agent")
    sub = parser.add_subparsers(dest="comando", required=True)
    m = sub.add_parser("misura", help="esegue i casi e stampa il rapporto")
    m.add_argument("--casi", default=None, help="i casi del banco (default: casi.md del pack)")
    m.add_argument("--profilo", help="il profilo di modelli.json da usare, sopra MODELLO del .env")
    m.add_argument("--modello", help="sovrascrive il nome del modello, a parita' di servizio")
    m.add_argument("--solo", nargs="+", help="solo questi casi, per id")
    m.add_argument("--out", help="scrive il rapporto su file")
    m.add_argument("--giri", type=int, default=1,
                   help="esegue ogni caso N volte: con uno solo non si "
                        "distingue una regressione dal rumore")
    m.add_argument("--senza-guardrail", action="store_true",
                   help="solo i casi sugli strumenti, senza quelli del pack")
    m.set_defaults(func=_misura)
    c = sub.add_parser("casi", help="stampa cosa misura il banco, in italiano")
    c.add_argument("--out", help="scrive l'elenco su file")
    c.set_defaults(func=_casi)
    args = parser.parse_args(argv)
    return asyncio.run(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
