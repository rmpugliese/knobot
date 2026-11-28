"""Filtri, natura, incrementale e prune, contro un sito finto."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.sources.config import SourcesConfig
from app.sources.store import SourceStore
from app.sources.sync import sync
from app.sources.wordpress import WordPressClient
from tests.fake_site import documento, transport

CONFIG = {
    "site": "https://sito.test",
    "output_dir": "sources",
    "other_language_markers": ["/en/"],
    "types": {"posts": "articolo", "pages": "pagina"},
    "exclude_slugs": ["grazie", "newsletter"],
    "nature_by_type": {"pages": "istituzionale"},
    "nature_by_category": {
        "Informazioni": "divulgativo",
        "Ricerca": "divulgativo",
        "Storie di glioblastoma": "testimonianza",
    },
    "default_nature": "divulgativo",
    "review_notes": {"servizi": "Da riscrivere."},
    "noise_selectors": ["script", ".sharedaddy"],
}


@pytest.fixture
def ambiente(tmp_path: Path):
    config_file = tmp_path / "sources.json"
    dati = {**CONFIG, "output_dir": str(tmp_path / "sources")}
    config_file.write_text(json.dumps(dati), encoding="utf-8")
    config = SourcesConfig.load(config_file)
    return config, SourceStore(config.output_dir)


def esegui(ambiente, posts, pages=None, **kwargs):
    config, store = ambiente
    client = WordPressClient(config.site, client=httpx.Client(transport=transport(posts, pages)))
    try:
        return sync(config, store, client, **kwargs)
    finally:
        client.close()


def natura_di(store: SourceStore, slug: str) -> str:
    return store.read_frontmatter(store.dir / f"{slug}.md")["natura"]


# ---------- filtri ----------

def test_altra_lingua_esclusa(ambiente):
    posts = [
        documento(1, "italiano", link="https://sito.test/italiano/"),
        documento(2, "english", link="https://sito.test/en/english/"),
    ]
    report = esegui(ambiente, posts)
    assert report.aggiunti == ["italiano"]


def test_slug_esclusi_dalla_configurazione(ambiente):
    report = esegui(ambiente, [documento(1, "grazie"), documento(2, "buono")])
    assert report.aggiunti == ["buono"]
    assert ("grazie", "escluso dalla configurazione") in report.saltati


def test_documento_senza_contenuto_saltato(ambiente):
    report = esegui(ambiente, [documento(1, "vuoto", contenuto="<div></div>")])
    assert report.aggiunti == []
    assert report.saltati[0][0] == "vuoto"


# ---------- natura ----------

def test_natura_dalle_categorie(ambiente):
    config, store = ambiente
    esegui(ambiente, [
        documento(1, "info", categorie=[1]),
        documento(2, "storia", categorie=[3]),
    ])
    assert natura_di(store, "info") == "divulgativo"
    assert natura_di(store, "storia") == "testimonianza"


def test_la_testimonianza_vince_sulle_altre_categorie(ambiente):
    """In caso di dubbio vince il trattamento piu' prudente: l'errore costoso
    e' scambiare un racconto per divulgazione."""
    config, store = ambiente
    esegui(ambiente, [documento(1, "mista", categorie=[1, 2, 3])])
    assert natura_di(store, "mista") == "testimonianza"


def test_le_pagine_sono_istituzionali(ambiente):
    config, store = ambiente
    esegui(ambiente, [], pages=[documento(9, "about", tipo="page")])
    assert natura_di(store, "about") == "istituzionale"


def test_categoria_sconosciuta_segnalata(ambiente):
    report = esegui(ambiente, [documento(1, "strano", categorie=[4])])
    assert report.avvisi
    assert "Speranza&Coraggio" in report.avvisi[0]


def test_nota_di_revisione_scritta_nella_sorgente(ambiente):
    config, store = ambiente
    esegui(ambiente, [], pages=[documento(9, "servizi", tipo="page")])
    assert store.read_frontmatter(store.dir / "servizi.md")["nota_revisione"] == "Da riscrivere."


# ---------- provenienza ----------

def test_provenienza_completa(ambiente):
    config, store = ambiente
    esegui(ambiente, [documento(7, "articolo", titolo="Un &amp; titolo", categorie=[1])])
    dati = store.read_frontmatter(store.dir / "articolo.md")
    assert dati["id"] == 7
    assert dati["url"] == "https://sito.test/articolo/"
    assert dati["modificato"] == "2026-01-01"
    assert dati["titolo"] == "Un & titolo"
    assert dati["tipo"] == "articolo"


# ---------- incrementale ----------

def test_secondo_giro_senza_modifiche_non_riscrive(ambiente):
    """Se l'incrementale non funzionasse, ogni sincronizzazione riscriverebbe
    tutto e la storia in git diventerebbe inservibile."""
    posts = [documento(1, "uno", categorie=[1]), documento(2, "due", categorie=[1])]
    primo = esegui(ambiente, posts)
    assert len(primo.aggiunti) == 2

    secondo = esegui(ambiente, posts)
    assert secondo.aggiunti == []
    assert secondo.aggiornati == []


def test_documento_modificato_viene_riscritto(ambiente):
    config, store = ambiente
    esegui(ambiente, [documento(1, "uno", categorie=[1], modificato="2026-01-01T10:00:00")])
    # Lo stato viene riportato indietro: il test controlla il tempo invece di
    # dipendere dall'orologio della macchina.
    store.save_state({"last_sync": "2026-03-01T00:00:00"})
    report = esegui(ambiente, [
        documento(1, "uno", categorie=[1], contenuto="<p>Testo cambiato davvero, piu' lungo.</p>",
                  modificato="2026-06-01T10:00:00")
    ])
    assert report.aggiornati == ["uno"]


def test_full_ignora_lo_stato_ma_non_riscrive_l_identico(ambiente):
    posts = [documento(1, "uno", categorie=[1])]
    esegui(ambiente, posts)
    report = esegui(ambiente, posts, full=True)
    assert report.invariati == ["uno"]
    assert report.aggiornati == []


# ---------- prune ----------

def test_prune_rimuove_solo_cio_che_e_sparito(ambiente):
    config, store = ambiente
    esegui(ambiente, [documento(1, "resta", categorie=[1]), documento(2, "sparisce", categorie=[1])])
    report = esegui(ambiente, [documento(1, "resta", categorie=[1])], full=True, prune=True)
    assert report.rimossi == ["sparisce.md"]
    assert (store.dir / "resta.md").exists()


def test_senza_prune_nulla_viene_rimosso(ambiente):
    config, store = ambiente
    esegui(ambiente, [documento(1, "resta", categorie=[1]), documento(2, "sparisce", categorie=[1])])
    esegui(ambiente, [documento(1, "resta", categorie=[1])], full=True)
    assert (store.dir / "sparisce.md").exists()


# ---------- altro ----------

def test_dry_run_non_scrive(ambiente):
    config, store = ambiente
    report = esegui(ambiente, [documento(1, "uno", categorie=[1])], dry_run=True)
    assert report.aggiunti == ["uno"]
    assert not store.files()


def test_slug_uguale_fra_articolo_e_pagina(ambiente):
    """Nessuna sovrascrittura silenziosa."""
    config, store = ambiente
    esegui(ambiente, [documento(1, "doppio", categorie=[1])],
           pages=[documento(2, "doppio", tipo="page")])
    nomi = {p.name for p in store.files()}
    assert "doppio.md" in nomi
    assert "doppio-2.md" in nomi


def test_indice_generato_e_coerente(ambiente):
    config, store = ambiente
    esegui(ambiente, [documento(1, "uno", categorie=[1]), documento(2, "due", categorie=[3])])
    indice = (store.dir / "INDEX.md").read_text(encoding="utf-8")
    assert "Documenti: 2" in indice
    assert "uno" in indice and "due" in indice
    assert "testimonianza" in indice


def test_sito_irraggiungibile(ambiente):
    config, store = ambiente

    def rifiuta(_request):
        raise httpx.ConnectError("connessione rifiutata")

    client = WordPressClient(config.site, client=httpx.Client(transport=httpx.MockTransport(rifiuta)))
    from app.sources.wordpress import SourceUnavailable

    with pytest.raises(SourceUnavailable):
        sync(config, store, client)
    assert not store.files()


def test_la_finestra_si_sovrappone_per_non_perdere_modifiche(ambiente):
    """Fra l'orologio del nostro server e quello del sito puo' esserci uno
    scarto, e un articolo modificato durante la sincronizzazione resterebbe
    fuori per sempre. Si riparte un po' indietro."""
    from app.sources.sync import SOVRAPPOSIZIONE, _con_sovrapposizione

    assert _con_sovrapposizione(None) is None
    assert _con_sovrapposizione("2026-05-10T12:00:00") == "2026-05-10T11:50:00"
    assert SOVRAPPOSIZIONE.total_seconds() > 0
    # Un valore illeggibile non deve far saltare la sincronizzazione.
    assert _con_sovrapposizione("non-una-data") == "non-una-data"
