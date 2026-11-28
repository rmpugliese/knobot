"""Orchestrazione della sincronizzazione.

Vive dentro l'applicazione e non in uno script isolato: alla Fase 10 il
cruscotto chiamera' questa funzione invece di riscriverla.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .config import SourcesConfig
from .store import Report, SourceStore, build_source
from .wordpress import WordPressClient

# L'ora di `since` viene dal nostro server, `modified_gmt` dal sito: se i due
# orologi divergono, o se un articolo viene modificato mentre la
# sincronizzazione e' in corso, la modifica sfugge e resta fuori per sempre.
# Si riparte un po' indietro: i documenti gia' allineati risultano comunque
# invariati, perche' il contenuto viene confrontato prima di scrivere.
SOVRAPPOSIZIONE = timedelta(minutes=10)


def _con_sovrapposizione(momento: str | None) -> str | None:
    if not momento:
        return None
    try:
        quando = datetime.fromisoformat(momento.rstrip('Z'))
    except ValueError:
        return momento
    return (quando - SOVRAPPOSIZIONE).isoformat()


def sync(
    config: SourcesConfig,
    store: SourceStore,
    client: WordPressClient,
    *,
    full: bool = False,
    since: str | None = None,
    prune: bool = False,
    dry_run: bool = False,
) -> Report:
    report = Report()
    state = store.load_state()
    if since is None and not full:
        since = _con_sovrapposizione(state.get("last_sync"))
    started = store.now()

    categories = client.categories()
    categorie_ignote: set[str] = set()

    for wp_type in config.types:
        for item in client.fetch(wp_type, since):
            slug = item.get("slug", "")

            if config.is_other_language(item["link"]):
                continue
            if slug in config.exclude_slugs:
                report.saltati.append((slug, "escluso dalla configurazione"))
                continue

            nomi = [categories.get(cid, str(cid)) for cid in item.get("categories", [])]
            _, riconosciuta = config.nature_for(item["type"], nomi)
            if not riconosciuta:
                categorie_ignote.update(nomi)

            source = build_source(item, config, categories)
            if source is None:
                report.saltati.append((slug, "nessun contenuto testuale"))
                continue

            stato = store.write(source, dry_run=dry_run)
            getattr(report, {"aggiunto": "aggiunti", "aggiornato": "aggiornati", "invariato": "invariati"}[stato]).append(slug)

    if categorie_ignote:
        # Una categoria nuova sul sito significa contenuti trattati con la
        # natura predefinita: va vista, non subita.
        report.avvisi.append(
            "Categorie non presenti in sources.json, trattate con la natura "
            f"predefinita: {', '.join(sorted(categorie_ignote))}"
        )

    if prune:
        # Serve l'elenco completo di cio' che e' pubblicato adesso, non solo il
        # modificato di recente: altrimenti si cancellerebbe tutto il resto.
        vivi: set[int] = set()
        for wp_type in config.types:
            for item in client.fetch(wp_type, None):
                if config.is_other_language(item["link"]) or item.get("slug") in config.exclude_slugs:
                    continue
                vivi.add(item["id"])
        report.rimossi = store.prune(vivi, dry_run=dry_run)

    store.write_index(dry_run=dry_run)

    if not dry_run:
        state["last_sync"] = started
        state["documenti"] = len(store.files())
        store.save_state(state)

    return report
