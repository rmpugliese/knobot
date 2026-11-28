"""Comandi per importare e ispezionare le sorgenti.

    python -m app.sources sync [--full] [--since DATA] [--prune] [--dry-run]
    python -m app.sources list [--natura N] [--categoria C]
    python -m app.sources show SLUG
    python -m app.sources search PAROLE [--limit N]
    python -m app.sources stats
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter

from .config import SourcesConfig
from .convert import plain_text
from .store import SourceStore
from .sync import sync
from .wordpress import SourceError, WordPressClient


def _store_and_config(args) -> tuple[SourcesConfig, SourceStore]:
    config = SourcesConfig.load(args.config)
    return config, SourceStore(config.output_dir)


def cmd_sync(args) -> int:
    config, store = _store_and_config(args)
    if config.origine in ("sitemap", "elenco"):
        # Un sito che non e' WordPress: le pagine una per una (Fase 11b).
        from .pagine import Lettore, sync_pagine

        lettore = Lettore(config)
        try:
            report = sync_pagine(config, store, lettore, prune=args.prune, dry_run=args.dry_run)
        except SourceError as exc:
            print(f"Errore [{exc.code}]: {exc}", file=sys.stderr)
            return 1
        finally:
            lettore.close()
    else:
        client = WordPressClient(config.site)
        try:
            report = sync(
                config, store, client,
                full=args.full, since=args.since, prune=args.prune, dry_run=args.dry_run,
            )
        except SourceError as exc:
            print(f"Errore [{exc.code}]: {exc}", file=sys.stderr)
            return 1
        finally:
            client.close()

    for etichetta, voci in (
        ("aggiunto", report.aggiunti),
        ("aggiornato", report.aggiornati),
        ("rimosso", report.rimossi),
    ):
        for voce in voci:
            print(f"  {etichetta:11s} {voce}")
    for slug, motivo in report.saltati:
        print(f"  {'saltato':11s} {slug} ({motivo})")
    for avviso in report.avvisi:
        print(f"\nAvviso: {avviso}")

    print(f"\n{report.summary()}" + ("  [prova a vuoto]" if args.dry_run else ""))
    return 0


def cmd_list(args) -> int:
    _, store = _store_and_config(args)
    righe = store.all_frontmatter()
    if args.natura:
        righe = [r for r in righe if r[1].get("natura") == args.natura]
    if args.categoria:
        righe = [r for r in righe if args.categoria in r[1].get("categorie", [])]
    for path, data in righe:
        print(f"  {data.get('natura', ''):14s} {data.get('modificato', ''):10s} "
              f"{str(data.get('parole', '')):>5s}p  {path.stem}")
    print(f"\n{len(righe)} documenti")
    return 0


def cmd_show(args) -> int:
    _, store = _store_and_config(args)
    path = store.dir / f"{args.slug}.md"
    if not path.exists():
        print(f"Non trovato: {args.slug}", file=sys.stderr)
        return 1
    print(path.read_text(encoding="utf-8"))
    return 0


def cmd_search(args) -> int:
    """Ricerca testuale per occorrenze.

    Non e' la ricerca per pertinenza della Fase 4: serve a guardare dentro il
    materiale prima di distillarlo, non all'agente.
    """
    _, store = _store_and_config(args)
    termini = [t.lower() for t in args.parole]
    trovati = 0

    for path, data in store.all_frontmatter():
        testo = plain_text(store.body(path))
        basso = testo.lower()
        if not all(t in basso for t in termini):
            continue
        trovati += 1
        if trovati > args.limit:
            continue
        posizione = basso.find(termini[0])
        inizio = max(0, posizione - 90)
        estratto = testo[inizio:inizio + 220]
        evidenziato = re.sub(f"({re.escape(termini[0])})", r">>>\1<<<", estratto, flags=re.I)
        print(f"\n  {path.stem}  [{data.get('natura', '')}, {data.get('modificato', '')}]")
        print(f"    …{evidenziato}…")

    print(f"\n{trovati} documenti contengono {' + '.join(termini)}")
    if trovati > args.limit:
        print(f"(mostrati i primi {args.limit})")
    return 0


def cmd_stats(args) -> int:
    _, store = _store_and_config(args)
    righe = store.all_frontmatter()
    if not righe:
        print("Nessuna sorgente. Lancia prima: python -m app.sources sync --full")
        return 1

    parole = sum(int(d.get("parole", 0)) for _, d in righe)
    print(f"Documenti: {len(righe)}   Parole: {parole:,}")

    print("\nPer natura:")
    for natura, n in Counter(d.get("natura", "?") for _, d in righe).most_common():
        p = sum(int(d.get("parole", 0)) for _, d in righe if d.get("natura") == natura)
        print(f"  {n:4d} doc  {p:7,d} parole   {natura}")

    print("\nPer tipo:")
    for tipo, n in Counter(d.get("tipo", "?") for _, d in righe).most_common():
        print(f"  {n:4d}  {tipo}")

    print("\nPer categoria:")
    for cat, n in Counter(c for _, d in righe for c in d.get("categorie", [])).most_common(10):
        print(f"  {n:4d}  {cat}")

    note = [p.stem for p, d in righe if d.get("nota_revisione")]
    if note:
        print(f"\nCon nota di revisione: {', '.join(note)}")

    stato = store.load_state()
    if stato.get("last_sync"):
        print(f"\nUltima sincronizzazione: {stato['last_sync']}Z")
    return 0


def cmd_rinatura(args) -> int:
    """Ricalcola la natura delle sorgenti gia' importate.

    Le sorgenti sono immutabili nel contenuto: questo tocca solo la riga
    `natura:`, che non viene dal sito ma da come noi decidiamo di trattare il
    documento. Quando quella decisione cambia — i numeri bimestrali smettono di
    essere divulgazione e diventano notiziari — rifare l'import di 266 documenti
    per una riga di metadati sarebbe uno spreco, e la storia la tiene git.
    """
    config = SourcesConfig.load(args.config)
    store = SourceStore(config.output_dir)
    cambiate = []
    for path in store.files():
        dati = store.read_frontmatter(path)
        if not dati:
            continue
        nuova, _ = config.nature_for(
            "page" if dati.get("tipo") == "pagina" else "post",
            list(dati.get("categorie") or []),
            str(dati.get("titolo", "")),
        )
        vecchia = str(dati.get("natura", ""))
        if nuova == vecchia:
            continue
        cambiate.append((path.stem, vecchia, nuova))
        if not args.dry_run:
            testo = path.read_text(encoding="utf-8")
            path.write_text(
                testo.replace(f"natura: {vecchia}\n", f"natura: {nuova}\n", 1),
                encoding="utf-8",
            )
    for slug, vecchia, nuova in cambiate:
        print(f"  {slug[:56]:58} {vecchia} -> {nuova}")
    modo = "da cambiare" if args.dry_run else "cambiate"
    print(f"\n{len(cambiate)} sorgenti {modo} su {len(store.files())}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.sources", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=str, default=None, help="percorso di sources.json (default: quello del pack di PACK_DIR)")
    sub = parser.add_subparsers(dest="comando", required=True)

    s = sub.add_parser("sync", help="importa o aggiorna le sorgenti")
    s.add_argument("--full", action="store_true", help="ignora lo stato e riscarica tutto")
    s.add_argument("--since", help="ISO 8601: scarica solo il modificato dopo")
    s.add_argument("--prune", action="store_true", help="rimuove cio' che non e' piu' pubblicato")
    s.add_argument("--dry-run", action="store_true", help="mostra cosa farebbe senza scrivere")
    s.set_defaults(func=cmd_sync)

    l = sub.add_parser("list", help="elenca le sorgenti")
    l.add_argument("--natura", choices=["divulgativo", "testimonianza", "istituzionale"])
    l.add_argument("--categoria")
    l.set_defaults(func=cmd_list)

    sh = sub.add_parser("show", help="stampa una sorgente")
    sh.add_argument("slug")
    sh.set_defaults(func=cmd_show)

    se = sub.add_parser("search", help="cerca per occorrenze nel testo")
    se.add_argument("parole", nargs="+")
    se.add_argument("--limit", type=int, default=10)
    se.set_defaults(func=cmd_search)

    st = sub.add_parser("stats", help="conteggi")
    st.set_defaults(func=cmd_stats)

    rn = sub.add_parser("rinatura", help="ricalcola la natura delle sorgenti importate")
    rn.add_argument("--dry-run", action="store_true")
    rn.set_defaults(func=cmd_rinatura)

    args = parser.parse_args(argv)
    if args.config:
        from pathlib import Path
        args.config = Path(args.config)
    return args.func(args)
