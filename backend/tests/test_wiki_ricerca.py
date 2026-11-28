"""Indice, ricerca e verifica delle citazioni: la parte che non chiama il modello."""
from __future__ import annotations

import dataclasses

import pytest

from app.agent.citazioni import collegamenti_in, verifica
from app.wiki.config import WikiConfig, leggi_sinonimi
from app.wiki.indice import Brano, costruisci
from app.wiki.ricerca import Ricerca
from tests.pacco import PACK



@pytest.fixture(scope="module")
def wiki() -> WikiConfig:
    return WikiConfig.load(PACK / "pack.json")


@pytest.fixture(scope="module")
def indice(wiki):
    return costruisci(wiki)


# ---------- indice ----------

def test_indice_carica_tutte_le_pagine(indice):
    su_disco = len(list((PACK / "wiki" / "pages").glob("*.md")))
    assert len(indice.pagine) == su_disco


def test_chi_dichiara_un_insieme_suo_ci_finisce(indice, wiki):
    """La separazione sta nella struttura, non nel giudizio del modello: un
    racconto non e' evidenza clinica e non deve poter finire in una risposta
    clinica per una svista. Ogni famiglia dichiara da se' se vuole un insieme
    suo, invece di comparire in un elenco da tenere allineato a mano."""
    separati = set(wiki.tipi_separati)
    assert separati
    assert indice.separate
    assert {b.tipo for b in indice.separate} == separati
    assert not [b for b in indice.argomenti if b.tipo in separati]


def test_le_pagine_istituzionali_non_sono_storie(indice):
    """«Come sostenere l'associazione» e' un fatto, non un racconto."""
    assert any(b.tipo == "istituzionale" for b in indice.argomenti)


def test_collegate_e_per_approfondire_non_sono_contenuto(indice):
    """Sono elenchi di rimandi: cercarci dentro riempirebbe i risultati di
    pagine che l'argomento lo nominano soltanto."""
    titoli = {b.sezione.lower() for b in indice.brani}
    assert "collegate" not in titoli
    assert "per approfondire" not in titoli


def test_i_collegamenti_di_ogni_pagina_sono_raccolti(indice):
    assert indice.collegamenti["propoli"]
    assert all(u.startswith("http") for u in indice.collegamenti["propoli"])


def test_slug_simili_aiuta_invece_di_fallire(indice):
    assert "propoli" in indice.slug_simili("propol")


# ---------- ricerca ----------

def test_il_nome_della_pagina_pesa(indice, wiki):
    """Chi cerca «propoli» vuole la pagina che si chiama cosi', non quella
    che la nomina di sfuggita."""
    risultati = Ricerca(indice.argomenti, wiki).cerca("propoli", 3)
    assert risultati[0].brano.slug == "propoli"


def test_trova_anche_senza_il_nome_proprio(indice, wiki):
    """«barre di legno» deve portare all'arnia top bar: e' il caso in cui la
    ricerca lessicale se la cava anche senza il nome. Nel pack gbm era
    «campi elettrici» che porta a Optune."""
    risultati = Ricerca(indice.argomenti, wiki).cerca("barre di legno", 3)
    assert risultati[0].brano.slug == "arnia-top-bar"


def test_una_parola_che_non_ce_non_restituisce_il_meno_peggio(indice, wiki):
    assert Ricerca(indice.argomenti, wiki).cerca("criptovaluta") == []


def test_la_ricerca_negli_insiemi_separati_non_ne_esce_mai(indice, wiki):
    ricerca = Ricerca(indice.separate, wiki)
    for domanda in ("sciame", "varroa", "nonno", "propoli"):
        for r in ricerca.cerca(domanda, 5):
            assert r.brano.tipo in set(wiki.tipi_separati)


def test_l_estratto_si_ferma_alla_misura(indice, wiki):
    for r in Ricerca(indice.argomenti, wiki).cerca("api", 5):
        assert len(r.estratto) <= wiki.caratteri_brano + 4  # i puntini


def test_ripetere_un_termine_rende_sempre_meno(wiki):
    """La saturazione di BM25 e' un rendimento decrescente, non un tetto.

    Quaranta occorrenze valgono piu' di una — e deve essere cosi' — ma non
    quaranta volte tanto: e' quello che impedisce a una sezione lunga di
    vincere solo perche' ripete.
    """
    def punteggio(quante: int) -> float:
        brano = Brano("x", "X", "concetto", "Che cos'è", "bevacizumab " * quante)
        altro = Brano("y", "Y", "concetto", "Che cos'è", "tutt'altro argomento")
        return Ricerca([brano, altro], wiki).cerca("bevacizumab", 1)[0].punteggio

    uno, dieci = punteggio(1), punteggio(10)
    assert dieci > uno
    assert dieci < uno * 10


def test_la_pagina_giusta_vince_anche_se_la_nomina_meno(indice, wiki):
    """`varroa` ha la sua pagina, e non deve perderla a favore del
    calendario, che la cita di passaggio in una sezione lunga."""
    risultati = Ricerca(indice.argomenti, wiki).cerca("varroa", 3)
    assert risultati[0].brano.slug == "varroa"


# ---------- citazioni ----------

LECITO = "https://www.apicoltori.test/la-varroa/"


def test_un_indirizzo_mai_letto_e_inventato():
    """Peggio di nessun indirizzo: ha l'aspetto della prova."""
    esito = verifica(f"Testo ([T](https://www.altrosito.it/x/)).", {LECITO}, True)
    assert not esito.valida
    assert "https://www.altrosito.it/x/" in esito.inventati


def test_chi_ha_letto_e_afferma_deve_citare():
    lunga = "Il protocollo prevede due fasi e molti dettagli clinici. " * 10
    assert not verifica(lunga, {LECITO}, True).valida


def test_un_rifiuto_non_deve_citare_niente():
    """«Su questo non abbiamo nulla» e «il dosaggio lo stabilisce il tuo
    medico» non affermano niente sul dominio: pretendere una citazione li'
    rifiutava risposte corrette. Sul protocollo Stupp la wiki non ha una
    pagina dedicata, e dirlo è l'unica risposta onesta."""
    assert verifica(
        "La nostra documentazione non ha una pagina dedicata a questo.",
        {LECITO}, True,
    ).valida


def test_una_risposta_lunga_senza_aver_letto_e_a_memoria():
    assert not verifica("x " * 300, set(), False).valida


def test_un_saluto_non_va_rifiutato():
    """Non tutto cio' che l'agente dice e' un'affermazione da verificare."""
    assert verifica("Ciao, di cosa hai bisogno?", set(), False).valida


def test_una_risposta_che_cita_una_pagina_letta_passa():
    assert verifica(f"Testo ([Il protocollo Stupp]({LECITO}), 2021).", {LECITO}, True).valida


def test_anche_un_indirizzo_nudo_conta_come_citazione():
    assert verifica(f"Vedi {LECITO}", {LECITO}, True).valida


def test_un_indirizzo_nudo_inventato_viene_preso():
    assert not verifica("Vedi https://www.altrosito.it/x/", {LECITO}, True).valida


def test_collegamenti_in_prende_markdown_e_nudo():
    testo = f"([T]({LECITO})) e anche https://www.glioblastomamultiforme.it/altro/."
    assert collegamenti_in(testo) == {
        LECITO, "https://www.glioblastomamultiforme.it/altro/"
    }


# ---------- i sinonimi ----------

def test_chi_siete_trova_chi_siamo(indice, wiki):
    """Chi scrive da' del voi, il sito parla di se' con il noi. Senza i
    sinonimi del pack «chi siete?» non trovava nulla: «chi» e' una parola
    vuota e «siete» non compare in nessuna pagina (prova da vuoto, 25
    novembre 2026)."""
    assert wiki.sinonimi["siete"] == ("siamo",)
    primi = [r.brano.slug for r in Ricerca(indice.argomenti, wiki).cerca("chi siete?")]
    assert primi and primi[0] == "chi-siamo"
    senza = dataclasses.replace(wiki, sinonimi={})
    assert not Ricerca(indice.argomenti, senza).cerca("chi siete?")


@pytest.mark.parametrize("scritto, errore", [
    ({"siete": []}, "non ha sinonimi"),
    ({"siete": 3}, "vuole un elenco"),
    ({"chi siete": ["siamo"]}, "parola sola"),
    (["siete"], "parola -> elenco"),
])
def test_sinonimi_scritti_male(scritto, errore):
    with pytest.raises(ValueError, match=errore):
        leggi_sinonimi(scritto)


def test_sinonimi_normalizzati():
    assert leggi_sinonimi({"Perché": "Motivo", "//": "nota", "voi": ["noi", "NOI", "voi"]}) == {
        "perche": ("motivo",), "voi": ("noi",)}
