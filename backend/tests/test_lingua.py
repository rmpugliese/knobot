"""In che lingua e' scritta la domanda.

Lo decide il codice contando le parole funzionali dichiarate nel pack, e non
una chiamata al modello: costa niente, e soprattutto e' **deterministico** —
piu' avanti il codice scrive al modello «la domanda e' in inglese» come un
fatto, non come un'ipotesi che a volte cambia idea.

Perche' serve: la wiki e la ricerca sono italiane. «How is glioblastoma
diagnosed?» recuperava zero pagine su nove in comune con la stessa domanda in
italiano — recuperava `glioblastoma-it-odv` e `gliobot`. Nessun guardrail puo'
ripararlo: quando il modello riceve il contesto, le pagine sbagliate sono gia'
arrivate.
"""
from __future__ import annotations

import dataclasses

import pytest

from app.wiki.config import Lingue, WikiConfig
from tests.pacco import PACK



@pytest.fixture(scope="module")
def lingue() -> Lingue:
    return WikiConfig.load(PACK / "pack.json").lingue


@pytest.mark.parametrize(
    "attesa,domanda",
    [
        ("it", "qualcuno ce l'ha fatta?"),
        ("it", "quali sono gli effetti collaterali?"),
        ("it", "mio padre ha 74 anni, può entrare in uno studio?"),
        ("it", "ho mal di testa fortissimo e ho vomitato tre volte"),
        ("en", "has anyone survived glioblastoma?"),
        ("en", "what are the side effects of temozolomide?"),
        ("en", "how is glioblastoma diagnosed?"),
        ("es", "¿cuáles son los efectos secundarios?"),
        ("es", "¿alguien ha sobrevivido al glioblastoma?"),
        ("fr", "quels sont les effets secondaires du temozolomide?"),
        ("de", "was sind die Nebenwirkungen von Temozolomid?"),
    ],
)
def test_riconosce_la_lingua(lingue, attesa, domanda):
    assert lingue.riconosci(domanda) == attesa


def test_una_parola_sola_non_e_una_lingua(lingue):
    """«Qualcuno ce l'ha fatta?» pescava un riscontro solo — «ce», che e'
    anche francese — e la domanda finiva tradotta dal francese."""
    assert lingue.riconosci("ce") == lingue.predefinita
    assert lingue.riconosci("temozolomide") == lingue.predefinita
    assert lingue.riconosci("") == lingue.predefinita


def test_senza_lingue_dichiarate_si_resta_in_quella_della_wiki():
    """Il codice non conosce nessuna lingua: se il pack non ne dichiara, non
    si traduce niente e non si cambia lingua alla risposta."""
    vuote = Lingue()
    assert vuote.riconosci("what are the side effects?") == "it"
    assert vuote.straniere == ()


def test_la_lingua_si_nomina_in_italiano(lingue):
    """Il codice scrive «rispondi in inglese», non «rispondi in en»."""
    assert lingue.nome("en") == "inglese"
    assert lingue.nome("xx") == "xx"


def test_un_pack_monolingue_non_traduce_mai(lingue):
    """Chi si rivolge a pazienti in una lingua sola lo dichiara nel pack."""
    sola = dataclasses.replace(
        lingue, parole={"it": lingue.parole["it"]}
    )
    assert sola.riconosci("what are the side effects of temozolomide?") == "it"
    assert sola.straniere == ()
