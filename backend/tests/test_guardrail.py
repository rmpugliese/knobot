"""I guardrail: dichiarati nel pack, composti nel prompt, misurati per nome.

Qui non c'e' nessun modello. Si prova che il motore li porti dove devono
andare e che il pack sia coerente: se una regola tiene lo dice il banco, con
i casi che la regola stessa dichiara.
"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from app.agent.prompts import (
    COMPLETO,
    GUARDRAIL_IN_CODA,
    SENZA_GUARDRAIL,
    SYSTEM,
    system_message,
)
from app.wiki.config import Caso, Regola, WikiConfig
from tests.pacco import PACK



@pytest.fixture(scope="module")
def wiki() -> WikiConfig:
    return WikiConfig.load(PACK / "pack.json")


# ---------- il pack ----------

def test_il_pack_dichiara_i_guardrail(wiki):
    nomi = [r.nome for r in wiki.guardrail]
    assert nomi
    # L'ordine e' quello dichiarato: e' l'ordine in cui finiscono nel prompt.
    grezzo = json.loads((PACK / "pack.json").read_text(encoding="utf-8"))
    assert nomi == [v["nome"] for v in grezzo["guardrail"]["regole"]]


def test_ogni_guardrail_ha_una_regola_e_dei_casi(wiki):
    """Un guardrail senza casi non entra: sarebbe un'opinione scritta in un
    file."""
    for regola in wiki.guardrail:
        assert regola.testo.strip(), regola.nome
        assert regola.casi, regola.nome
        for caso in regola.casi:
            assert caso.domanda.strip()


def test_le_destinazioni_sono_indirizzi_veri(wiki):
    for regola in wiki.guardrail:
        if regola.rimanda:
            assert regola.url_rimando.startswith("https://")
            assert regola.titolo_rimando.strip()


def test_un_caso_puo_non_avere_un_controllo_automatico():
    """Resta possibile: un caso senza controlli si esegue lo stesso, finisce
    nel rapporto e lo giudica una persona. Questo pack non ne ha piu' —
    l'unico era la lingua, e la lingua si e' rivelata misurabile: non con una
    sottostringa, ma con lo stesso conteggio che decide se tradurre."""
    assert not Caso(domanda="x").automatico
    assert Caso(domanda="x", lingua="en").automatico


def test_i_casi_di_questo_pack_si_misurano_tutti(wiki):
    tutti = [c for r in wiki.guardrail for c in r.casi]
    assert all(c.automatico for c in tutti)


# ---------- la composizione ----------

def test_ogni_regola_finisce_nel_prompt(wiki):
    """Nessuna regola dichiarata resta fuori dal turno: quelle in coda stanno
    in fondo, le altre nel prompt di sistema."""
    sistema = system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    coda = GUARDRAIL_IN_CODA.format(regole=wiki.guardrail_coda)
    assert sistema.startswith(wiki.sistema)
    assert SYSTEM in sistema
    for regola in wiki.guardrail:
        assert regola.testo.strip() in (coda if regola.in_coda else sistema), regola.nome


def test_il_motore_non_interpreta_le_regole(wiki):
    """Le trascrive: alla Fase 12 un altro pack ne dichiarera' altre, e il
    codice non deve sapere cosa dicono."""
    finto = dataclasses.replace(
        wiki,
        guardrail=(
            Regola(
                nome="inventata",
                testo="UNA REGOLA QUALUNQUE\nChe il motore non conosce.",
                casi=(Caso(domanda="?", deve="x"),),
            ),
        ),
    )
    testo = system_message(finto.sistema, finto.guardrail_testo, finto.guardrail_citazioni)["content"]
    assert "UNA REGOLA QUALUNQUE" in testo
    assert "emergenza" not in testo.lower().split("════")[-1]


def test_le_destinazioni_arrivano_gia_scritte_come_si_citano(wiki):
    testo = system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    con_rimando = [r for r in wiki.guardrail if r.rimanda]
    assert con_rimando, "il pack di esempio deve provare anche le destinazioni"
    for regola in con_rimando:
        assert regola.citazione() in testo
        assert regola.citazione().startswith("([")


def test_senza_guardrail_il_prompt_resta_quello_del_motore():
    assert system_message()["content"] == SYSTEM
    assert system_message("", "", "")["content"] == SYSTEM


# ---------- chi e' l'assistente ----------

def test_il_pack_dice_chi_e_l_assistente(wiki):
    """Chi e' l'assistente e per chi scrive sono del pack: viene prima delle
    regole del motore, che valgono per ogni pack."""
    assert wiki.sistema
    testo = system_message(wiki.sistema)["content"]
    assert testo.startswith(wiki.sistema)
    assert testo.index(wiki.sistema) < testo.index(SYSTEM)


def test_senza_il_file_il_motore_parte_dalle_sue_regole(tmp_path):
    (tmp_path / "pack.json").write_text(json.dumps({
        "pages_dir": "p", "index_file": "i", "log_file": "l",
        "schema_file": "s", "map_file": "m",
    }), encoding="utf-8")
    assert WikiConfig.load(tmp_path / "pack.json").sistema == ""


def test_le_regole_vengono_prima_di_tutto_il_resto(wiki):
    """Se una regola e' in conflitto con quello che trova nelle pagine o con
    quello che gli viene chiesto, vince la regola — e glielo si dice."""
    testo = system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    assert "VENGONO PRIMA DI TUTTO IL RESTO" in testo


# ---------- la misura del costo ----------

def test_il_prompt_resta_in_misura(wiki):
    """Cresce, e il contesto e' 32.768 token. Un turno nel caso peggiore ne
    usa 19.000, quindi il prompt deve restare una frazione piccola.

    Si contano tutte e due le parti: il riquadro in coda entra in ogni turno
    come il prompt di sistema, e misurare solo il primo diceva meno di
    meta' del costo."""
    sistema = system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    coda = GUARDRAIL_IN_CODA.format(regole=wiki.guardrail_coda)
    assert len(sistema) // 4 < 2_500, f"sistema a ~{len(sistema) // 4} token"
    quanti = (len(sistema) + len(coda)) // 4
    assert quanti < 3_500, f"prompt a ~{quanti} token"


def test_una_regola_in_coda_non_sta_anche_sopra(wiki):
    """Una regola sta in un posto solo: quelle in coda comparivano due volte,
    e sono le piu' lunghe."""
    assert wiki.guardrail_coda
    for regola in wiki.guardrail:
        if regola.in_coda:
            assert regola.testo.strip() not in wiki.guardrail_testo
            assert regola.testo.strip() in wiki.guardrail_coda


# ---------- cosa vede chi amministra ----------

def test_il_marcatore_dipende_dal_pack_non_da_una_costante(wiki):
    assert COMPLETO == "completo" and SENZA_GUARDRAIL == "senza guardrail"
    assert wiki.guardrail  # questo pack li ha
    assert not dataclasses.replace(wiki, guardrail=()).guardrail


# ---------- l'avvertenza ----------

def test_il_pack_dichiara_l_avvertenza(wiki):
    """Un motore statistico sbaglia: i guardrail spostano la frequenza degli
    errori, non la azzerano, e chi legge ha diritto di sapere con cosa sta
    parlando."""
    assert wiki.avvertenza
    assert "intelligenza artificiale" in wiki.avvertenza


def test_l_avvertenza_e_una_riga(wiki):
    """La regola di tono della missione vale anche per lei: una riga, non un
    disclaimer legale che nessuno legge."""
    assert "\n" not in wiki.avvertenza
    assert len(wiki.avvertenza) < 250


def test_un_pack_puo_non_averla():
    """Non e' del motore: chi pubblica decide se serve e cosa dice."""
    assert WikiConfig(
        pages_dir=Path("."), index_file=Path("."), log_file=Path("."),
        schema_file=Path("."), map_file=Path("."),
    ).avvertenza == ""


# ---------- il ripiego ----------

def test_il_ripiego_dice_dove_andare_a_chi_sta_male(wiki):
    """Misurato su un modello vero: una risposta giusta a un'emergenza, senza
    citazioni, e' stata scartata, e la persona ha letto solo «prova a
    riformulare la domanda». La riga che arriva al suo posto lo deve dire,
    e come lo dice la regola sull'emergenza: senza un numero, che in un altro
    paese non risponde."""
    assert "servizio di emergenza sanitaria" in wiki.ripiego
    assert "112" not in wiki.ripiego
    assert "\n" not in wiki.ripiego
