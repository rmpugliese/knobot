"""Verifica meccanica delle pagine.

I controlli sono deterministici di proposito: una pagina distillata la scrive
un modello, e l'unica difesa che non dipende da lui è una regola eseguibile.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.sources.config import SourcesConfig
from app.wiki.check import ERRORE, Checker
from app.wiki.config import WikiConfig
from app.wiki.store import WikiStore
from tests.pacco import PACK

PAGINA_BUONA = """---
nome: "Temozolomide"
tipo: entita/prodotto
aggiornata: 2026-09-13
fonti: [articolo-uno]
---

# Temozolomide

## In breve

Un farmaco chemioterapico.

## Che cos'è

Danneggia il DNA delle cellule ([Articolo uno](https://sito.test/articolo-uno/), 2021).

## Stato attuale

Resta parte del protocollo ([Articolo uno](https://sito.test/articolo-uno/), 2021).

## Collegate

## Per approfondire

- [Articolo uno](https://sito.test/articolo-uno/) — 2021
"""


@pytest.fixture
def ambiente(tmp_path: Path):
    sorgenti = tmp_path / "sources"
    sorgenti.mkdir()
    for slug, natura in (("articolo-uno", "divulgativo"), ("storia-di-anna", "testimonianza")):
        (sorgenti / f"{slug}.md").write_text(
            f"---\nid: 1\ntipo: articolo\nslug: {slug}\nurl: https://sito.test/{slug}/\n"
            f'titolo: "T"\npubblicato: 2021-01-01\nmodificato: 2021-01-01\n'
            f"categorie: []\nnatura: {natura}\nparole: 100\n---\n\n# T\n\ntesto\n",
            encoding="utf-8",
        )

    pagine = tmp_path / "pages"
    pagine.mkdir()

    wiki_file = tmp_path / "wiki.json"
    base = json.loads((PACK / "pack.json").read_text(encoding="utf-8"))
    base.update({
        "pages_dir": str(pagine), "index_file": str(tmp_path / "index.md"),
        "log_file": str(tmp_path / "log.md"), "schema_file": str(tmp_path / "SCHEMA.md"),
        "map_file": str(tmp_path / "MAPPA.md"),
    })
    wiki_file.write_text(json.dumps(base), encoding="utf-8")
    (tmp_path / "SCHEMA.md").write_text("# Schema\n", encoding="utf-8")

    sources_file = tmp_path / "sources.json"
    sources_file.write_text(json.dumps({
        "site": "https://sito.test", "output_dir": str(sorgenti),
        "types": {"posts": "articolo"}, "default_nature": "divulgativo",
    }), encoding="utf-8")

    wiki = WikiConfig.load(wiki_file)
    return wiki, SourcesConfig.load(sources_file), pagine


def esegui(ambiente, contenuti: dict[str, str]):
    wiki, sources, pagine = ambiente
    for slug, testo in contenuti.items():
        (pagine / f"{slug}.md").write_text(testo, encoding="utf-8")
    return Checker(wiki, sources).run()


def errori(trovati):
    return [f for f in trovati if f.livello == ERRORE]


def test_pagina_conforme_non_produce_errori(ambiente):
    assert errori(esegui(ambiente, {"temozolomide": PAGINA_BUONA})) == []


def test_sezione_obbligatoria_mancante(ambiente):
    senza = PAGINA_BUONA.replace("## Stato attuale\n\nResta parte del protocollo ([Articolo uno](https://sito.test/articolo-uno/), 2021).\n\n", "")
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": senza}))]
    assert any("Stato attuale" in m for m in messaggi)


def test_sezione_di_contenuto_senza_citazione(ambiente):
    """È il difetto che questa fase deve rendere impossibile: un'affermazione
    che suona bene e non rimanda a niente."""
    senza = PAGINA_BUONA.replace(
        "Danneggia il DNA delle cellule ([Articolo uno](https://sito.test/articolo-uno/), 2021).",
        "Danneggia il DNA delle cellule.",
    )
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": senza}))]
    assert any("non cita alcuna fonte" in m for m in messaggi)


def test_collegamento_fuori_dal_sito(ambiente):
    fuori = PAGINA_BUONA.replace("https://sito.test/articolo-uno/", "https://wikipedia.org/x", 1)
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": fuori}))]
    assert any("fuori dal sito" in m for m in messaggi)


def test_per_approfondire_mancante(ambiente):
    senza = PAGINA_BUONA.split("## Per approfondire")[0]
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": senza}))]
    assert any("Per approfondire" in m for m in messaggi)


def test_fonte_inesistente(ambiente):
    rotta = PAGINA_BUONA.replace("fonti: [articolo-uno]", "fonti: [articolo-che-non-esiste]")
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": rotta}))]
    assert any("inesistente" in m for m in messaggi)


def test_una_testimonianza_non_puo_alimentare_un_entita(ambiente):
    """La regola più importante della fase: un racconto non diventa una prova."""
    rotta = PAGINA_BUONA.replace("fonti: [articolo-uno]", "fonti: [articolo-uno, storia-di-anna]")
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": rotta}))]
    assert any("testimonianza" in m and "non può alimentare" in m for m in messaggi)


def test_una_pagina_di_testimonianza_puo_citare_una_testimonianza(ambiente):
    racconto = """---
nome: "La storia di Anna"
tipo: testimonianza
aggiornata: 2026-09-13
fonti: [storia-di-anna]
---

# La storia di Anna

## In breve

Il racconto di Anna.

## Il racconto

Anna ha raccontato la sua esperienza ([Articolo](https://sito.test/storia-di-anna/), 2022).

## Per approfondire

- [Articolo](https://sito.test/storia-di-anna/) — 2022
"""
    assert errori(esegui(ambiente, {"storia-di-anna": racconto})) == []


def test_tipo_sconosciuto(ambiente):
    rotta = PAGINA_BUONA.replace("tipo: entita/prodotto", "tipo: entita/inventata")
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"x": rotta}))]
    assert any("tipo sconosciuto" in m for m in messaggi)


def test_sezione_inventata_produce_un_avviso_non_un_errore(ambiente):
    """Il modello inventerà sezioni: va visto, non deve bloccare tutto."""
    con_extra = PAGINA_BUONA + "\n## Curiosità\n\nQualcosa.\n"
    trovati = esegui(ambiente, {"temozolomide": con_extra})
    assert errori(trovati) == []
    assert any("non prevista" in f.messaggio for f in trovati)


def test_rimando_a_pagina_inesistente(ambiente):
    con_rimando = PAGINA_BUONA + "\n## Collegate\n\n[[pagina-che-non-esiste]]\n"
    trovati = esegui(ambiente, {"temozolomide": con_rimando})
    assert any("non esiste" in f.messaggio for f in trovati)


def test_indice_e_registro(ambiente):
    wiki, _, _ = ambiente
    esegui(ambiente, {"temozolomide": PAGINA_BUONA})
    store = WikiStore(wiki)

    store.write_index()
    indice = wiki.index_file.read_text(encoding="utf-8")
    assert "Pagine: 1" in indice
    assert "temozolomide" in indice
    assert "chemioterapico" in indice  # la sintesi viene da «In breve»

    store.log("ingest", "articolo-uno", ["temozolomide"])
    voci = store.log_entries()
    assert len(voci) == 1
    assert voci[0][1] == "ingest"
    assert voci[0][2] == "articolo-uno | temozolomide"


def test_una_pagina_con_una_sola_fonte_non_la_ripete_a_ogni_riga():
    """I numeri bimestrali hanno una fonte sola — il numero stesso — e ogni
    notizia viene da li'. Ripetere lo stesso indirizzo quaranta volte non
    aggiunge nulla: la citazione sta in «Per approfondire»."""
    from pathlib import Path

    from app.sources.config import SourcesConfig
    from app.wiki.check import ERRORE, Checker
    from app.wiki.config import WikiConfig
    from app.wiki.page import Page

    radice = Path(__file__).resolve().parents[2]
    wiki = WikiConfig.load(PACK / "pack.json")
    checker = Checker(wiki, SourcesConfig.load(PACK / "sources.json"))
    fonte = next(iter(checker.natura_per_slug))
    page = Page.parse("n", f"""---
nome: Un numero
tipo: notiziario
fonti: [{fonte}]
---

# Un numero

## In breve

Riassunto.

## Le notizie

- **Uno studio** — con i suoi numeri.

## Per approfondire

- [Il numero](https://www.glioblastomamultiforme.it/{fonte}/) — 2025
""")
    assert page is not None
    gravi = [f for f in checker.check_page(page, set()) if f.livello == ERRORE]
    assert not [f for f in gravi if "non cita alcuna fonte" in f.messaggio]


def test_un_periodico_non_ha_limite_di_misura():
    """Il limite esiste perché una pagina che cresce a ogni fonte diventa
    illeggibile e fa crescere il costo di ogni ingest che la tocca. Una pagina
    con una fonte sola non cresce: la sua lunghezza dipende da quanto quel
    numero contiene, e comprimerla vorrebbe dire buttare via delle notizie."""
    from pathlib import Path

    from app.wiki.config import WikiConfig

    wiki = WikiConfig.load(PACK / "pack.json")
    assert wiki.family_of("notiziario").lunghezza_libera
    assert not wiki.family_of("concetto").lunghezza_libera


def _sorgente_con_data(ambiente) -> None:
    """Una sorgente il cui sito mette la data prima dello slug."""
    wiki, sources, _ = ambiente
    (sources.output_dir / "articolo-datato.md").write_text(
        "---\nid: 2\ntipo: articolo\nslug: articolo-datato\n"
        "url: https://sito.test/2024/12/25/articolo-datato/\n"
        'titolo: "D"\npubblicato: 2024-12-25\nmodificato: 2024-12-25\n'
        "categorie: []\nnatura: divulgativo\nparole: 100\n---\n\n# D\n\ntesto\n",
        encoding="utf-8",
    )


def test_un_indirizzo_con_la_data_esiste(ambiente):
    """Trovato con il secondo pack: perlconsulting.it mette la data nei suoi
    indirizzi, e il controllo, che li leggeva come slug, scartava ogni pagina
    distillata dai suoi articoli."""
    _sorgente_con_data(ambiente)
    datata = PAGINA_BUONA.replace(
        "fonti: [articolo-uno]", "fonti: [articolo-datato]"
    ).replace("https://sito.test/articolo-uno/", "https://sito.test/2024/12/25/articolo-datato/")
    assert errori(esegui(ambiente, {"temozolomide": datata})) == []


def test_un_percorso_inventato_resta_inesistente(ambiente):
    """Lo slug giusto sotto una data sbagliata e' comunque un 404."""
    _sorgente_con_data(ambiente)
    sbagliata = PAGINA_BUONA.replace(
        "fonti: [articolo-uno]", "fonti: [articolo-datato]"
    ).replace("https://sito.test/articolo-uno/", "https://sito.test/2023/01/01/articolo-datato/")
    messaggi = [f.messaggio for f in errori(esegui(ambiente, {"temozolomide": sbagliata}))]
    assert any("pagina inesistente" in m for m in messaggi)


# ---------- i documenti PDF (Fase 11b) ----------

def _con_documento(ambiente):
    """Un documento di 12 pagine in due capitoli, servito dal backend."""
    wiki, sources, pagine = ambiente
    for dal, al in ((1, 5), (6, 12)):
        (sources.output_dir / f"guida-p{dal}.md").write_text(
            f"---\nid: {10**12 + dal}\ntipo: documento\nslug: guida-p{dal}\n"
            f"url: https://chat.sito.test/documenti/guida.pdf#page={dal}\n"
            f'titolo: "Guida"\npubblicato: 2026-11-26\nmodificato: 2026-11-26\n'
            f'categorie: []\nnatura: divulgativo\nparole: 100\ndocumento: "guida.pdf"\npagine: "{dal}-{al}"\n'
            "---\n\n# Guida\n\ntesto\n", encoding="utf-8")
    return ambiente


@pytest.mark.parametrize("indirizzo, problema", [
    ("https://chat.sito.test/documenti/guida.pdf#page=9", None),
    ("https://chat.sito.test/documenti/guida.pdf", None),
    ("https://chat.sito.test/documenti/guida.pdf#page=13", "la pagina 13 non c'è: il documento ne ha 12"),
    ("https://chat.sito.test/documenti/guida.pdf#capitolo-2", "si cita con #page=N"),
    ("https://chat.sito.test/documenti/altra.pdf#page=1", "fuori dal sito"),
])
def test_la_citazione_di_un_documento(ambiente, indirizzo, problema):
    pagina = PAGINA_BUONA.replace("https://sito.test/articolo-uno/", indirizzo, 1)
    messaggi = [f.messaggio for f in errori(esegui(_con_documento(ambiente), {"temozolomide": pagina}))]
    if problema is None:
        assert messaggi == []
    else:
        assert any(problema in m for m in messaggi), messaggi
