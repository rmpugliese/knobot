"""Comandi della wiki.

    python -m app.wiki estimate  quanto costa in tempo, prima di partire
    python -m app.wiki map       propone quali pagine deve avere la wiki
    python -m app.wiki aggiorna  porta nella wiki cio' che e' cambiato sul sito
python -m app.wiki ingest    distilla le sorgenti, una alla volta
    python -m app.wiki check     verifica meccanica delle pagine
    python -m app.wiki lint      cosa va guardato da una persona
    python -m app.wiki comprimi  riscrive piu' corte le sezioni lunghe\n    python -m app.wiki ripara    rimette in rotta i collegamenti storpiati
    python -m app.wiki index     rigenera wiki/index.md
    python -m app.wiki stats     conteggi
    python -m app.wiki show SLUG stampa una pagina
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from ..llm.client import LLMError
from ..sources.config import SourcesConfig
from ..sources.store import SourceStore
from .check import Checker, ERRORE, has_errors
from .collegamenti import Riparatore, ripara_wikilinks
from .comprimi import comprimi_sezione, sezioni_lunghe
from .config import WikiConfig
from .estimate import estimate
from .ingest import Esito, Ingest, frequenze_corpus, ordina_sorgenti, sorgenti_per_voce
from .lint import Lint, rapporto
from .llm import completa
from .page import Section
from .mapping import (
    Voce,
    applica_correzioni,
    controlla_mappa,
    deduplica,
    leggi_mappa,
    parse_voci,
    render_mappa,
    mappa_racconti,
    revisiona,
    vista_condensata,
)
from .prompts import MAPPATURA_UTENTE, mappatura_sistema
from .store import WikiStore


def _configs(args) -> tuple[WikiConfig, SourcesConfig]:
    return WikiConfig.load(args.config), SourcesConfig.load(args.sources)


def cmd_estimate(args) -> int:
    wiki, sources = _configs(args)
    print(estimate(SourceStore(sources.output_dir), wiki.ingest_nature).render())
    return 0


def cmd_map(args) -> int:
    if not _preflight():
        return 1
    wiki, sources = _configs(args)
    store = SourceStore(sources.output_dir)
    tipi = set(wiki.types)

    righe = [
        (path, dati) for path, dati in store.all_frontmatter()
        if dati.get("natura") in wiki.ingest_nature
    ]
    percorsi = ordina_sorgenti(righe, wiki.ingest_ultime_per_titolo)
    if args.limite:
        percorsi = percorsi[: args.limite]

    voci = [] if args.rifai else leggi_mappa(wiki, tipi)
    tipi_entita = {t for t in tipi if t.startswith("entita/")}
    tipi_concetto = tipi - tipi_entita
    r = wiki.redazione
    passate = [
        ("entita", mappatura_sistema("entita", r.opera, r.entita, r.non_sono_pagine), tipi_entita),
        ("concetti", mappatura_sistema("concetti", r.opera, r.concetti, r.non_sono_pagine), tipi_concetto),
    ]

    print(f"{len(percorsi)} sorgenti, {len(voci)} voci gia' nella mappa")
    print(f"due passate per lotto: entita' e concetti separati, perche' i concetti")
    print(f"si dimenticano quando si chiede tutto insieme\n")

    for inizio in range(0, len(percorsi), args.lotto):
        gruppo = percorsi[inizio : inizio + args.lotto]
        fonti = "\n\n".join(vista_condensata(store, p) for p in gruppo)
        n_lotto = inizio // args.lotto + 1

        for nome, sistema, tipi_passata in passate:
            if not tipi_passata:
                continue
            risposta = completa(
                sistema,
                MAPPATURA_UTENTE.format(tipi=", ".join(sorted(tipi_passata)), fonti=fonti),
            )
            proposte, scarti = parse_voci(risposta, tipi_passata)
            prima = len(voci)
            voci = deduplica(voci + proposte)
            print(f"  lotto {n_lotto} / {nome}: {len(proposte)} proposte, "
                  f"+{len(voci) - prima} nuove (totale {len(voci)})")
            for scarto in scarti[:3]:
                print(f"      scartato: {scarto}")

        if not args.dry_run:
            wiki.map_file.parent.mkdir(parents=True, exist_ok=True)
            wiki.map_file.write_text(render_mappa(voci, len(percorsi)), encoding="utf-8")

    problemi = controlla_mappa(voci)
    for problema in problemi:
        print(f"  problema: {problema}")

    print(f"\n{len(voci)} voci in {wiki.map_file}")
    print("Rivedila e correggila a mano prima di lanciare l'ingest.")
    return 1 if problemi else 0


def cmd_revisiona(args) -> int:
    wiki, _ = _configs(args)
    voci = leggi_mappa(wiki, set(wiki.types))
    if not voci:
        print("Mappa vuota: lancia prima `map`.", file=sys.stderr)
        return 1

    trovati = revisiona(voci, wiki)
    totale = sum(len(v) for v in trovati.values())
    print(f"{len(voci)} voci nella mappa, {totale} punti da guardare\n")
    for categoria, righe in trovati.items():
        print(f"## {categoria} ({len(righe)})")
        for riga in righe:
            print(f"  {riga}")
        print()
    print(f"Correggi a mano {wiki.map_file}, poi rilancia questo comando.")
    return 0


def _preflight() -> bool:
    """Dice quale modello verra' usato davvero, e prova che risponda.

    La distillazione e' girata per intero contro il modello sbagliato perche'
    nessuno lo stampava mai: la configurazione conteneva ancora quello della
    prima fase. Un lavoro di ore deve dichiarare con cosa lo sta facendo.
    """
    from ..config import ignorate_dal_profilo, settings_wiki

    config = settings_wiki()
    print(f"modello:  {config.llm_model}" + (f" (profilo {config.modello})" if config.modello else ""))
    for riga in ignorate_dal_profilo(config):
        print(f"ATTENZIONE: {riga}")
    print(f"endpoint: {config.llm_base_url}")
    print(f"budget:   {config.llm_max_tokens:,} token di output")
    try:
        completa("Rispondi con una sola parola.", "Di' soltanto: pronto")
    except Exception as exc:
        print(f"\nIl modello non risponde: {exc}", file=sys.stderr)
        return False
    print()
    return True


def cmd_ingest(args) -> int:
    if not _preflight():
        return 1
    _ingest(args)
    return 0


def _ingest(args) -> list[Esito]:
    """La distillazione, che restituisce l'esito di ogni sorgente.

    Separata da `cmd_ingest` perche' `aggiorna` deve sapere com'e' andata
    ciascuna — per riprovare quelle in cui il modello ha sbagliato — e la
    stampa sola non glielo dice.
    """
    wiki, sources = _configs(args)
    store = SourceStore(sources.output_dir)
    tipi = set(wiki.types)

    voci = leggi_mappa(wiki, tipi)
    if not voci:
        print(f"Mappa vuota o assente: lancia prima `map`. Atteso in {wiki.map_file}", file=sys.stderr)
        return []

    pagina_per_sorgente: dict[str, str] = {}
    if args.racconti:
        nature = set(wiki.nature_in_famiglia)
        # Solo le pagine che NON sono racconti: quelle dei racconti sono
        # esattamente cio' che stiamo per ricalcolare, e considerarle occupate
        # farebbe collidere ogni pagina con se stessa.
        tipi_racconto = set(wiki.nature_in_famiglia.values())
        riservati = {v.slug for v in voci if v.tipo not in tipi_racconto}
        for natura, tipo in wiki.nature_in_famiglia.items():
            solo = [(p, d) for p, d in store.all_frontmatter()
                    if d.get("natura") == natura]
            _, _, mappa = mappa_racconti(
                solo, tipo, wiki.soglia_somiglianza, riservati,
                fondi=bool(getattr(wiki.family_of(tipo), "fondi_doppioni", True)),
            )
            riservati |= set(mappa.values())
            pagina_per_sorgente |= mappa
    else:
        nature = set(wiki.ingest_nature)

    righe = [
        (path, dati) for path, dati in store.all_frontmatter()
        if dati.get("natura") in nature
    ]
    percorsi = ordina_sorgenti(righe, wiki.ingest_ultime_per_titolo)

    conferma = None
    if args.approva:
        stato = {"sempre": False}

        def conferma(page, esistente):
            if stato["sempre"]:
                return True
            print(f"\n  --- {'AGGIORNA' if esistente else 'CREA'} {page.slug} ({page.tipo}) ---")
            breve = page.section("In breve")
            if breve:
                print(f"      {' '.join(breve.corpo.split())[:200]}")
            print(f"      sezioni: {', '.join(page.titoli_sezioni)}")
            print(f"      fonti: {', '.join(page.fonti)}")
            risposta = input("      scrivere? [s/N/tutti] ").strip().lower()
            if risposta == "tutti":
                stato["sempre"] = True
                return True
            return risposta == "s"

    df, n_fonti = frequenze_corpus([store.body(p) for p, _ in righe])
    ingest = Ingest(
        wiki, Checker(wiki, sources), store, voci, completa,
        max_pagine=wiki.max_pagine_per_sorgente, conferma=conferma,
        df=df, n_fonti=n_fonti,
    )
    ingest.pagina_per_sorgente = pagina_per_sorgente
    ingest.pagina_forzata = args.pagina
    ingest.riparatore = Riparatore(
        [
            {
                "slug": str(dati.get("slug", path.stem)),
                "url": str(dati.get("url", "")),
                "titolo": str(dati.get("titolo", "")),
            }
            for path, dati in store.all_frontmatter()
        ],
        sources.site,
    )

    if args.solo:
        ingest.dimentica(set(args.solo))
        percorsi = [p for p in percorsi if p.stem in set(args.solo)]
    fatte = set() if args.rifai else ingest.fatte()
    da_fare = [p for p in percorsi if p.stem not in fatte]
    if args.limite:
        da_fare = da_fare[: args.limite]

    print(f"{len(da_fare)} sorgenti da distillare ({len(fatte)} gia' fatte)\n")
    toccate: set[str] = set()
    esiti: list[Esito] = []

    for n, path in enumerate(da_fare, 1):
        print(f"[{n}/{len(da_fare)}] {path.stem}", flush=True)
        esito = ingest.una_sorgente(path, dry_run=args.dry_run)
        esiti.append(esito)
        if esito.saltata:
            print(f"      saltata: {esito.saltata}")
        for slug in esito.pagine:
            print(f"      scritta: {slug}")
            toccate.add(slug)
        for problema in esito.problemi:
            print(f"      problema: {problema}")

    if not args.dry_run and toccate:
        WikiStore(wiki).write_index()
    print(f"\n{len(toccate)} pagine toccate" + ("  [prova a vuoto]" if args.dry_run else ""))
    rimaste = [e.sorgente for e in esiti if e.passeggero]
    if rimaste:
        print(f"{len(rimaste)} sorgenti non distillate perche' il servizio del modello non ha "
              "risposto. Non sono segnate come fatte: rilancia la distillazione e riprende "
              "solo queste.")
    return esiti


def _ritentabile(esito: Esito) -> bool:
    """Se vale la pena chiedere di nuovo al modello.

    Si', quando non ha scritto niente per colpa sua: nessun blocco di pagina,
    un indirizzo inventato, una pagina rifiutata perche' perdeva contenuto.
    Ogni chiamata e' indipendente, e sugli articoli di novembre 2026 la
    pagina buona del Navigator e' uscita alla terza prova. No, quando e'
    stata saltata per una ragione che non cambia riprovando — una sorgente
    senza nessuna pagina pertinente nella mappa resta tale.
    """
    return not esito.pagine and not esito.saltata and bool(esito.problemi)


def cmd_aggiorna(args) -> int:
    """Porta nella wiki cio' che e' cambiato sul sito: un comando invece di sei.

    Sincronizza, poi distilla solo cio' che la sincronizzazione ha portato —
    nuovo o aggiornato — ciascuno per la sua strada: gli articoli si fondono
    nelle pagine di argomento, storie, notiziari e pagine istituzionali
    diventano una pagina ciascuno. Poi aggancia i notiziari alla serie,
    rigenera l'indice e verifica.

    Due cose che faceva a mano chi lo faceva a mano, e che qui fa il codice:
    un articolo **aggiornato** si ridistilla — l'ingest lo considerava gia'
    fatto e lo saltava, e la pagina dell'associazione, con l'IBAN cambiato,
    sarebbe rimasta com'era — e una sorgente su cui il modello sbaglia si
    riprova, fino a `--tentativi` volte.

    Non tocca le sorgenti che erano gia' in archivio e non sono mai state
    distillate: se ce ne sono, qualcuno le ha lasciate fuori apposta.
    """
    if not _preflight():
        return 1
    wiki, sources = _configs(args)
    store = SourceStore(sources.output_dir)

    print("1. Sincronizzo con il sito")
    from ..sources.sync import sync
    from ..sources.wordpress import WordPressClient

    client = WordPressClient(sources.site)
    try:
        report = sync(sources, store, client)
    finally:
        client.close()
    print(f"   {report.summary()}")
    for avviso in report.avvisi:
        print(f"   avviso: {avviso}")
    portate = report.aggiunti + report.aggiornati
    if not portate:
        print("\nNiente di nuovo sul sito.")
        return 0

    natura = {
        str(dati.get("slug", path.stem)): str(dati.get("natura", ""))
        for path, dati in store.all_frontmatter()
    }
    singole = [s for s in portate if natura.get(s) in wiki.nature_in_famiglia]
    da_fondere = [s for s in portate if natura.get(s) in wiki.ingest_nature]
    for s in portate:
        etichetta = "una pagina sua" if s in singole else (
            "da fondere" if s in da_fondere else "natura non distillabile")
        print(f"   {s}  [{natura.get(s, '?')}, {etichetta}]")

    def distilla(slugs: list[str], racconti: bool) -> list[Esito]:
        finali: list[Esito] = []
        for slug in slugs:
            for tentativo in range(1, args.tentativi + 1):
                if tentativo > 1:
                    print(f"   riprovo ({tentativo}/{args.tentativi})")
                ns = argparse.Namespace(**{
                    **vars(args), "solo": [slug], "racconti": racconti,
                    "dry_run": False, "limite": None, "rifai": False, "pagina": None,
                })
                esiti = _ingest(ns)
                esito = esiti[0] if esiti else None
                if esito is None or not _ritentabile(esito):
                    break
            if esito is not None:
                finali.append(esito)
        return finali

    esiti: list[Esito] = []
    if da_fondere:
        print("\n2. Fondo gli articoli nelle pagine di argomento")
        esiti += distilla(da_fondere, racconti=False)
    if singole:
        print("\n3. Una pagina per ogni storia, notiziario o pagina istituzionale")
        cmd_racconti(argparse.Namespace(**{**vars(args), "dry_run": False}))
        esiti += distilla(singole, racconti=True)
    if any(natura.get(s) == "notiziario" for s in singole):
        print("\n4. Aggancio i notiziari alla serie")
        cmd_incatena(argparse.Namespace(**{**vars(args), "dry_run": False}))

    print("\n5. Indice e verifica")
    cmd_index(argparse.Namespace(**{**vars(args), "dry_run": False}))
    errori = cmd_check(args)

    scritte = sorted({p for e in esiti for p in e.pagine})
    mancate = [e for e in esiti if not e.pagine]
    print("\n" + "=" * 60)
    print(f"Pagine scritte: {', '.join(scritte) if scritte else 'nessuna'}")
    for e in mancate:
        motivo = e.saltata or "; ".join(e.problemi[-2:]) or "nessuna pagina cambiata"
        print(f"Non entrata: {e.sorgente}\n   {motivo}")
        if e.saltata and "pertinente" in e.saltata:
            print("   e' un argomento senza pagina: serve una voce nella mappa, "
                  "oppure `ingest --solo ... --pagina SLUG` se una pagina c'e'")
    print("\nLe pagine sono nel repository: `git diff wiki/` per rileggerle,")
    print("e `POST /reload` per farle vedere al servizio senza riavviarlo.")
    return errori


def cmd_check(args) -> int:
    wiki, sources = _configs(args)
    trovati = Checker(wiki, sources).run()

    for finding in sorted(trovati, key=lambda f: (f.livello != ERRORE, f.pagina)):
        print(f"  {finding}")

    errori = sum(1 for f in trovati if f.livello == ERRORE)
    avvisi = len(trovati) - errori
    pagine = len(WikiStore(wiki).pages())
    print(f"\n{pagine} pagine verificate: {errori} errori, {avvisi} avvisi")
    return 1 if has_errors(trovati) else 0


def cmd_racconti(args) -> int:
    """Aggiunge alla mappa una voce per ogni storia, senza chiamare il modello.

    Per le testimonianze la mappatura non e' un giudizio: fondere il racconto
    di due persone sarebbe sbagliato, quindi non c'e' nulla da decidere e non
    c'e' ragione di chiederlo a un modello.
    """
    wiki, sources = _configs(args)
    store = SourceStore(sources.output_dir)

    esistenti = leggi_mappa(wiki, set(wiki.types))
    # Solo le voci che NON sono racconti: quelle dei racconti sono esattamente
    # cio' che stiamo per ricalcolare, e considerarle occupate farebbe
    # collidere ogni pagina con se stessa — il comando riscriveva la mappa
    # intera a ogni giro invece di aggiungere cio' che mancava. E' la stessa
    # ragione per cui l'ingest le esclude.
    tipi_racconto = set(wiki.nature_in_famiglia.values())
    riservati = {v.slug for v in esistenti if v.tipo not in tipi_racconto}
    nuove: list[Voce] = []
    tutti_fusi: list[tuple[str, str]] = []

    for natura, tipo in wiki.nature_in_famiglia.items():
        righe = [
            (path, dati) for path, dati in store.all_frontmatter()
            if dati.get("natura") == natura
        ]
        voci, fusi, _ = mappa_racconti(
            righe, tipo, wiki.soglia_somiglianza, riservati,
            fondi=bool(getattr(wiki.family_of(tipo), "fondi_doppioni", True)),
        )
        riservati |= {v.slug for v in voci}
        nuove += voci
        tutti_fusi += fusi
        print(f"  {natura}: {len(righe)} sorgenti -> {len(voci)} pagine, "
              f"{len(fusi)} fuse")

    for sorgente, pagina in tutti_fusi:
        print(f"      fusa: {sorgente}\n            dentro {pagina}")

    if args.dry_run:
        print(f"\n{len(nuove)} voci da aggiungere (niente scritto)")
        return 0

    # Le voci ricalcolate sostituiscono le vecchie, non si aggiungono: sono
    # le stesse pagine, derivate dalle stesse sorgenti.
    tutte = [v for v in esistenti if v.tipo not in tipi_racconto] + nuove
    wiki.map_file.write_text(
        render_mappa(tutte, len(store.files())), encoding="utf-8"
    )
    print(f"\n{len(tutte)} voci in {wiki.map_file} (+{len(nuove)})")
    return 0


def cmd_lint(args) -> int:
    """Guarda l'insieme, non la singola pagina.

    `check` verifica che una pagina sia ben formata; il lint cerca cio' che
    nessuna pagina presa da sola puo' rivelare — una sorgente che non e'
    arrivata da nessuna parte, un concetto che manca, un'affermazione che una
    fonte piu' recente ha superato.
    """
    from datetime import date

    wiki, sources = _configs(args)
    # Le domande arrivate al chatbot e rimaste senza risposta: dal registro
    # delle conversazioni del pack, se ce n'e' uno.
    from ..config import settings
    from ..registro.scrittore import Registro as RegistroConversazioni

    from ..archivio import nome_pack
    from ..registro.valutazione import Valutazioni

    config = settings()
    registro = RegistroConversazioni(config.log_path, nome_pack(config.pack_path), config.log_giorni)
    conversazioni = registro.righe()
    valutazioni = list(Valutazioni(registro.cartella).ultime().values())
    lint = Lint(wiki, sources, conversazioni, valutazioni)
    rilievi = lint.run(set(args.solo) if args.solo else None)

    if args.superate:
        coppie = lint.coppie_sospette()
        # Si dice quanto costa prima di spenderlo: su questo progetto una
        # stima sbagliata e' gia' costata tre volte.
        print(f"{len(coppie)} coppie da verificare, circa "
              f"{len(coppie) * 20 // 60} minuti")
        if not args.dry_run and not _preflight():
            return 1
        if args.dry_run:
            rilievi += lint.rilievi_da_coppie(coppie)
        else:
            for i, (page, slug, _) in enumerate(coppie, 1):
                print(f"[{i}/{len(coppie)}] {page.slug} <- {slug[:44]}", flush=True)
                try:
                    rilievo = lint.giudica(page, slug, completa)
                except LLMError as errore:
                    # Un rilievo che salta non ferma il lint.
                    print(f"      problema: {errore}", flush=True)
                    continue
                if rilievo:
                    print("      SUPERATA", flush=True)
                    rilievi.append(rilievo)

    saltati = () if args.superate else ("divergenze con fonti più recenti",)
    testo = rapporto(rilievi, date.today().isoformat(), wiki, saltati=saltati)
    destinazione = Path(args.out) if args.out else wiki.pages_dir.parent / "LINT.md"
    if args.dry_run:
        print(testo)
    else:
        destinazione.write_text(testo, encoding="utf-8")
        print(testo.split("## ")[0])
        print(f"rapporto in {destinazione}")
    # Non e' un controllo che blocca: e' un rapporto.
    return 0


def cmd_comprimi(args) -> int:
    """Riscrive piu' corte le sezioni oltre la misura, una alla volta.

    Lavoro locale su un testo breve: e' la forma in cui un modello piccolo
    lavora bene. Cio' che il programma verifica non e' la qualita' della
    scrittura, che non saprebbe giudicare, ma un invariante — le fonti citate
    restano tutte. Se non regge, si tiene l'originale.
    """
    if not _preflight():
        return 1
    wiki, sources = _configs(args)
    store = WikiStore(wiki)

    lavoro = []
    for page in store.pages():
        if args.solo and page.slug not in set(args.solo):
            continue
        for titolo in sezioni_lunghe(page, wiki):
            lavoro.append((page, titolo))
    lavoro.sort(key=lambda x: len(x[0].section(x[1]).corpo), reverse=True)
    if args.limite:
        lavoro = lavoro[: args.limite]

    print(f"\n{len(lavoro)} sezioni da comprimere (limite {wiki.caratteri_max_sezione:,} caratteri)\n")

    fatte, rifiutate, risparmio = 0, [], 0
    toccate: dict[str, object] = {}
    for i, (page, titolo) in enumerate(lavoro, 1):
        print(f"[{i}/{len(lavoro)}] {page.slug} / {titolo}")
        try:
            esito = comprimi_sezione(page, titolo, wiki, completa)
        except LLMError as errore:
            print(f"      problema: {errore}")
            continue
        if esito is None:
            continue
        if esito.riuscita:
            fatte += 1
            risparmio += esito.prima - esito.dopo
            toccate[page.slug] = page
            coda = "  (ancora oltre la misura)" if esito.ancora_oltre else ""
            print(f"      {esito.prima:,} -> {esito.dopo:,} caratteri{coda}")
        else:
            rifiutate.append(esito)
            print(f"      tenuto l'originale: {esito.motivo}")

    if not args.dry_run:
        for page in toccate.values():
            store.write(page)

    print(f"\n{fatte} sezioni compresse, {len(rifiutate)} lasciate come erano")
    print(f"{risparmio:,} caratteri in meno su {len(toccate)} pagine"
          + ("  [prova a vuoto]" if args.dry_run else ""))
    if rifiutate:
        print("\nda guardare a mano:")
        for e in rifiutate:
            print(f"  {e.pagina} / {e.sezione}: {e.motivo}")
    if toccate and not args.dry_run:
        print(f"\nindice: {store.write_index()} voci")
    return 0


def cmd_completa_mappa(args) -> int:
    """Scrive le pagine che la mappa prevede e che non sono mai nate.

    Non e' una lacuna di contenuto: quarantasette delle quarantotto voci
    mancanti hanno sorgenti che ne parlano. E' che nella selezione lessicale
    altre pagine vincevano sempre, e con al massimo due pagine per sorgente
    quelle voci non arrivavano mai in cima. Qui la pagina si fissa e si
    prendono le sue sorgenti migliori.
    """
    if not _preflight():
        return 1
    wiki, sources = _configs(args)
    store = SourceStore(sources.output_dir)
    tipi = set(wiki.types)
    voci = leggi_mappa(wiki, tipi)

    righe = [
        (path, dati) for path, dati in store.all_frontmatter()
        if dati.get("natura") in wiki.ingest_nature
    ]
    testi = {str(d.get("slug", p.stem)): store.body(p) for p, d in righe}
    df, n_fonti = frequenze_corpus(list(testi.values()))

    esistenti = WikiStore(wiki).slugs
    esperienze = set(wiki.tipi_con("esperienza"))
    mancanti = [
        v for v in voci
        if v.slug not in esistenti and v.tipo not in esperienze
        and (not args.solo or v.slug in set(args.solo))
    ]
    if args.limite:
        mancanti = mancanti[: args.limite]

    print(f"\n{len(mancanti)} pagine da scrivere, "
          f"circa {len(mancanti) * args.fonti * 50 // 60} minuti\n")

    fatte, vuote = 0, []
    for i, voce in enumerate(mancanti, 1):
        scelte = sorgenti_per_voce(
            voce, testi, df, n_fonti, args.fonti, wiki.frequenza_massima_chiave
        )
        print(f"[{i}/{len(mancanti)}] {voce.slug}  ({len(scelte)} sorgenti)", flush=True)
        if not scelte:
            vuote.append(voce.slug)
            print("      nessuna sorgente ne parla", flush=True)
            continue

        ingest = Ingest(
            wiki, Checker(wiki, sources), store, voci, completa,
            max_pagine=wiki.max_pagine_per_sorgente, df=df, n_fonti=n_fonti,
        )
        ingest.pagina_forzata = voce.slug
        ingest.riparatore = Riparatore(
            [
                {"slug": str(d.get("slug", p.stem)), "url": str(d.get("url", "")),
                 "titolo": str(d.get("titolo", ""))}
                for p, d in store.all_frontmatter()
            ],
            sources.site,
        )
        ingest.dimentica(set(scelte))
        for slug in scelte:
            esito = ingest.una_sorgente(store.dir / f"{slug}.md", dry_run=args.dry_run)
            for problema in esito.problemi:
                print(f"      problema: {problema}", flush=True)
        if voce.slug in WikiStore(wiki).slugs:
            fatte += 1
            print("      scritta", flush=True)

    print(f"\n{fatte} pagine scritte su {len(mancanti)}")
    if vuote:
        print(f"{len(vuote)} senza sorgenti: {', '.join(vuote)}")
    if fatte and not args.dry_run:
        print(f"indice: {WikiStore(wiki).write_index()} voci")
    return 0


def cmd_incatena(args) -> int:
    """Collega i numeri di un periodico in una catena, dal piu' vecchio al piu'
    nuovo.

    I numeri bimestrali risultavano orfani: nessuna pagina li nomina, perche'
    nessuno rimanda a «il numero di marzo». La tentazione era esentarli dal
    controllo sulle pagine orfane, ma un controllo che riporta solo cio' che si
    e' gia' deciso di non guardare non riporta niente. La navigazione va resa
    vera, e per un periodico la navigazione vera e' la successione: si legge il
    numero precedente e il successivo.

    Deterministico: l'ordine e' quello delle date, e non c'e' niente da
    decidere.
    """
    wiki, sources = _configs(args)
    store = WikiStore(wiki)
    sorgenti = SourceStore(sources.output_dir)
    date = {
        str(dati.get("slug", path.stem)): str(dati.get("pubblicato", ""))[:10]
        for path, dati in sorgenti.all_frontmatter()
    }

    famiglie = set(wiki.tipi_con("in_successione"))
    pagine = [p for p in store.pages() if p.tipo in famiglie]
    pagine.sort(key=lambda p: (min((date.get(f, "") for f in p.fonti), default=""), p.slug))
    if len(pagine) < 2:
        print("meno di due numeri: niente da incatenare")
        return 0

    toccate = 0
    for i, page in enumerate(pagine):
        vicini = []
        if i:
            vicini.append(f"[[{pagine[i - 1].slug}]]")
        if i + 1 < len(pagine):
            vicini.append(f"[[{pagine[i + 1].slug}]]")
        sezione = page.section("Collegate")
        nuovo_corpo = ", ".join(vicini)
        if sezione is None:
            page.sezioni.append(Section("Collegate", nuovo_corpo))
        elif sezione.corpo.strip() == nuovo_corpo:
            continue
        else:
            sezione.corpo = nuovo_corpo
        if not args.dry_run:
            store.write(page)
        toccate += 1

    print(f"{len(pagine)} numeri in catena, {toccate} pagine aggiornate"
          + ("  [prova a vuoto]" if args.dry_run else ""))
    if toccate and not args.dry_run:
        print(f"indice: {store.write_index()} voci")
    return 0


def cmd_ripara(args) -> int:
    """Ripara i collegamenti che il modello ha ricopiato male.

    Deterministico: l'indirizzo giusto lo conosce il codice, perche' ogni
    citazione nasce da una sorgente che sta su disco. Non serve il modello, e
    soprattutto non si deve rileggere nulla.
    """
    wiki, sources = _configs(args)
    store = WikiStore(wiki)
    source_store = SourceStore(sources.output_dir)

    sorgenti = [
        {
            "slug": str(dati.get("slug", path.stem)),
            "url": str(dati.get("url", "")),
            "titolo": str(dati.get("titolo", "")),
        }
        for path, dati in source_store.all_frontmatter()
    ]
    riparatore = Riparatore(sorgenti, sources.site)
    esistenti = store.slugs

    fatte, arrese, toccate = [], [], []
    for page in store.pages():
        cambiata = False
        for sezione in page.sezioni:
            corpo, f1, a1 = riparatore.ripara_testo(sezione.corpo, page.slug)
            corpo, f2, a2 = ripara_wikilinks(corpo, page.slug, esistenti)
            if corpo != sezione.corpo:
                sezione.corpo = corpo
                cambiata = True
            fatte += f1 + f2
            arrese += a1 + a2
        if cambiata:
            toccate.append(page.slug)
            store.write(page, dry_run=args.dry_run)

    for r in sorted(fatte, key=lambda r: (r.pagina, r.come)):
        print(f"  [{r.come}] {r.pagina}: {r.prima[:60]} -> {r.dopo}")
    for a in sorted(arrese, key=lambda a: a.pagina):
        # Non si indovina: un collegamento riparato male manda chi legge
        # sull'articolo sbagliato, che e' peggio di un 404.
        print(f"  [da guardare] {a.pagina}: {a.motivo} — {a.testo[:60]}")

    modo = "da riparare" if args.dry_run else "riparati"
    print(f"\n{len(fatte)} collegamenti {modo} su {len(toccate)} pagine, "
          f"{len(arrese)} lasciati a una persona")
    if not args.dry_run and toccate:
        print(f"indice: {store.write_index()} voci")
    return 0


def cmd_index(args) -> int:
    wiki, _ = _configs(args)
    n = WikiStore(wiki).write_index(dry_run=args.dry_run)
    print(f"{n} pagine nell'indice" + ("  [prova a vuoto]" if args.dry_run else ""))
    return 0


def cmd_stats(args) -> int:
    wiki, _ = _configs(args)
    store = WikiStore(wiki)
    pagine = store.pages()
    if not pagine:
        print("Nessuna pagina. La distillazione non è ancora stata eseguita.")
        return 0

    print(f"Pagine: {len(pagine)}")
    print("\nPer tipo:")
    for tipo, n in Counter(p.tipo for p in pagine).most_common():
        print(f"  {n:4d}  {tipo}")

    fonti = Counter(f for p in pagine for f in p.fonti)
    print(f"\nSorgenti citate: {len(fonti)}")
    senza = [p.slug for p in pagine if not p.fonti]
    if senza:
        print(f"Pagine senza fonti: {', '.join(senza)}")

    voci = store.log_entries()
    if voci:
        print(f"\nVoci nel registro: {len(voci)}   ultima: {voci[-1][0]}")
    return 0


def cmd_show(args) -> int:
    wiki, _ = _configs(args)
    path = WikiStore(wiki).path_for(args.slug)
    if not path.exists():
        print(f"Non trovata: {args.slug}", file=sys.stderr)
        return 1
    print(path.read_text(encoding="utf-8"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.wiki", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=str, default=None, help="percorso di pack.json (default: quello del pack di PACK_DIR)")
    parser.add_argument("--sources", type=str, default=None, help="percorso di sources.json (default: quello del pack di PACK_DIR)")
    parser.add_argument("--profilo", default=None, help="il profilo di modelli.json da usare, sopra MODELLO_WIKI e MODELLO del .env")
    sub = parser.add_subparsers(dest="comando", required=True)

    e = sub.add_parser("estimate", help="stima il tempo prima di partire")
    e.set_defaults(func=cmd_estimate)

    m = sub.add_parser("map", help="propone quali pagine deve avere la wiki")
    m.add_argument("--lotto", type=int, default=25, help="sorgenti per chiamata (contesto limitato)")
    m.add_argument("--limite", type=int, help="esamina solo le prime N sorgenti")
    m.add_argument("--rifai", action="store_true", help="ignora la mappa esistente")
    m.add_argument("--dry-run", action="store_true")
    m.set_defaults(func=cmd_map)

    r = sub.add_parser("revisiona", help="segnala cosa guardare nella mappa")
    r.set_defaults(func=cmd_revisiona)

    g = sub.add_parser("ingest", help="distilla le sorgenti, una alla volta")
    g.add_argument("--limite", type=int, help="ferma dopo N sorgenti")
    g.add_argument("--rifai", action="store_true", help="ignora lo stato e ricomincia")
    g.add_argument("--solo", nargs="+", metavar="SLUG", help="ripete solo queste sorgenti")
    g.add_argument("--no-approva", dest="approva", action="store_false",
                   help="non chiedere conferma prima di scrivere")
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--pagina",
                   help="costruisci questa pagina dalle sorgenti scelte, invece "
                        "di lasciare che la selezione lessicale decida")
    g.add_argument("--racconti", action="store_true",
                   help="distilla testimonianze e istituzionali, una pagina per storia")
    g.set_defaults(func=cmd_ingest, approva=True)

    ag = sub.add_parser(
        "aggiorna", help="porta nella wiki cio' che e' cambiato sul sito"
    )
    ag.add_argument("--no-approva", dest="approva", action="store_false",
                    help="scrive senza chiedere: le pagine si rileggono con git diff")
    ag.add_argument("--tentativi", type=int, default=3,
                    help="quante volte riprovare una sorgente su cui il modello sbaglia")
    ag.set_defaults(func=cmd_aggiorna, approva=True)

    c = sub.add_parser("check", help="verifica meccanica delle pagine")
    c.set_defaults(func=cmd_check)

    ra = sub.add_parser("racconti",
                        help="aggiunge alla mappa una voce per ogni storia")
    ra.add_argument("--dry-run", action="store_true")
    ra.set_defaults(func=cmd_racconti)

    li = sub.add_parser("lint", help="cosa nella wiki va guardato da una persona")
    li.add_argument("--solo", nargs="+", help="solo questi controlli")
    li.add_argument("--out", help="dove scrivere il rapporto")
    li.add_argument("--superate", action="store_true",
                    help="cerca anche le affermazioni superate da fonti piu' recenti")
    li.add_argument("--dry-run", action="store_true", help="stampa senza scrivere")
    li.set_defaults(func=cmd_lint)

    co = sub.add_parser("comprimi",
                        help="riscrive piu' corte le sezioni oltre la misura")
    co.add_argument("--limite", type=int, help="quante sezioni al massimo")
    co.add_argument("--solo", nargs="+", help="solo queste pagine")
    co.add_argument("--dry-run", action="store_true")
    co.set_defaults(func=cmd_comprimi)

    cm = sub.add_parser("completa-mappa",
                        help="scrive le pagine previste dalla mappa e mai nate")
    cm.add_argument("--fonti", type=int, default=2,
                    help="quante sorgenti per pagina (predefinito 2)")
    cm.add_argument("--limite", type=int, help="quante pagine al massimo")
    cm.add_argument("--solo", nargs="+", help="solo queste voci")
    cm.add_argument("--dry-run", action="store_true")
    cm.set_defaults(func=cmd_completa_mappa)

    ic = sub.add_parser("incatena",
                        help="collega i numeri di un periodico in successione")
    ic.add_argument("--dry-run", action="store_true")
    ic.set_defaults(func=cmd_incatena)

    rp = sub.add_parser("ripara", help="rimette in rotta i collegamenti storpiati")
    rp.add_argument("--dry-run", action="store_true",
                    help="mostra cosa cambierebbe senza scrivere")
    rp.set_defaults(func=cmd_ripara)

    i = sub.add_parser("index", help="rigenera l'indice")
    i.add_argument("--dry-run", action="store_true")
    i.set_defaults(func=cmd_index)

    s = sub.add_parser("stats", help="conteggi")
    s.set_defaults(func=cmd_stats)

    sh = sub.add_parser("show", help="stampa una pagina")
    sh.add_argument("slug")
    sh.set_defaults(func=cmd_show)

    args = parser.parse_args(argv)
    if args.profilo:
        from ..config import usa_profilo

        usa_profilo(args.profilo, wiki=True)
    from pathlib import Path
    args.config = Path(args.config) if args.config else None
    args.sources = Path(args.sources) if args.sources else None
    return args.func(args)
