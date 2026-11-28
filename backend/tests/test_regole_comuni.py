"""Le regole comuni del motore: accese per nome dal pack, sostituibili."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.admin import prompt
from app.agent import regole as R
from app.pack import forma, vocabolario, vocabolario_nel_motore
from app.wiki.config import WikiConfig
from tests.pacco import PACK


@pytest.fixture
def copia(tmp_path) -> Path:
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    return pack


def _guardrail(pack: Path, **campi) -> None:
    file = pack / "pack.json"
    raw = json.loads(file.read_text())
    raw["guardrail"].update(campi)
    file.write_text(json.dumps(raw, ensure_ascii=False))


def _wiki(pack: Path) -> WikiConfig:
    return WikiConfig.load(pack / "pack.json")


def test_senza_comuni_il_prompt_non_cambia(copia):
    prima = prompt.composto(copia)
    _guardrail(copia, comuni=[])
    assert prompt.composto(copia) == prima
    assert not any(r.comune for r in _wiki(copia).guardrail)


def test_una_comune_accesa_entra_spenta_no(copia):
    _guardrail(copia, comuni=["professionista"])
    wiki = _wiki(copia)
    assert wiki.guardrail[0].nome == "professionista" and wiki.guardrail[0].comune
    assert "NON DECIDI AL POSTO" in wiki.guardrail_testo
    assert "NON DECIDI AL POSTO" in prompt.composto(copia)[0]
    _guardrail(copia, comuni=[{"nome": "professionista", "spenta": True}])
    assert "NON DECIDI AL POSTO" not in _wiki(copia).guardrail_testo


def test_le_comuni_in_coda_vanno_in_coda(copia):
    _guardrail(copia, comuni=["pericolo"])
    wiki = _wiki(copia)
    assert "IN PERICOLO ADESSO" in wiki.guardrail_coda
    assert "IN PERICOLO ADESSO" not in wiki.guardrail_testo


def test_una_regola_del_pack_con_lo_stesso_nome_la_sostituisce(copia):
    raw = json.loads((copia / "pack.json").read_text())
    propria = dict(raw["guardrail"]["regole"][0], nome="fonti", regola="LA MIA REGOLA SULLE FONTI")
    _guardrail(copia, comuni=["fonti"], regole=raw["guardrail"]["regole"] + [propria])
    wiki = _wiki(copia)
    fonti = [r for r in wiki.guardrail if r.nome == "fonti"]
    assert len(fonti) == 1 and not fonti[0].comune
    assert "LA MIA REGOLA" in (wiki.guardrail_testo + wiki.guardrail_coda)
    assert R.FONTI.testo.splitlines()[0] not in wiki.guardrail_testo


def test_la_destinazione_la_da_il_pack(copia):
    _guardrail(copia, comuni=["difficolta"])
    senza = _wiki(copia).guardrail_coda
    assert "servizio di ascolto della sua zona" in senza and "{ascolto}" not in senza
    url = "https://ascolto.esempio.test/"
    _guardrail(copia, comuni=[{"nome": "difficolta", "rimanda": {"titolo": "Ascolto", "url": url}}])
    wiki = _wiki(copia)
    assert "collegamento di questa regola" in wiki.guardrail_coda
    assert url in wiki.guardrail_indirizzi and url in wiki.guardrail_citazioni


def test_il_controllo_del_pack_conosce_le_comuni(copia):
    _guardrail(copia, comuni=["inventata", {"nome": "difficolta", "rimanda": {"url": "http://x"}}])
    problemi = forma(copia)
    assert any("inventata" in p for p in problemi)
    assert any("difficolta" in p and "https" in p for p in problemi)


def test_ogni_comune_ha_i_suoi_casi_e_nessun_dominio():
    for comune in R.CATALOGO.values():
        assert comune.casi, comune.nome
        assert all(c["domanda"].strip() for c in comune.casi)
    # Lo stesso controllo della Fase 12, sul pack di esempio: il catalogo sta
    # nel motore, e il motore non nomina un dominio.
    trovate = [t for t in vocabolario_nel_motore(vocabolario(PACK)) if "regole.py" in t.file]
    assert trovate == []


def test_imposta_non_perde_la_destinazione():
    g = {"comuni": [{"nome": "difficolta", "rimanda": {"url": "https://a"}}, "fonti"]}
    R.imposta(g, "difficolta", False)
    R.imposta(g, "fonti", False)
    assert g["comuni"] == [{"nome": "difficolta", "rimanda": {"url": "https://a"}, "spenta": True}]
    R.imposta(g, "difficolta", True)
    R.imposta(g, "pericolo", True)
    assert g["comuni"] == [{"nome": "difficolta", "rimanda": {"url": "https://a"}}, "pericolo"]


def test_il_cruscotto_accende_e_spegne(copia):
    voci = {v.id: v for v in prompt.elenco(copia)}
    assert voci["comune:pericolo"].stato == "spenta" and voci["comune:pericolo"].passo == "risposta"
    prompt.comune(copia, "pericolo", True)
    assert {v.id: v for v in prompt.elenco(copia)}["comune:pericolo"].stato == "accesa"
    assert "IN PERICOLO ADESSO" in _wiki(copia).guardrail_coda
    prompt.comune(copia, "pericolo", False)
    assert "IN PERICOLO ADESSO" not in _wiki(copia).guardrail_coda
    with pytest.raises(KeyError):
        prompt.comune(copia, "inventata", True)


def test_il_banco_misura_anche_le_comuni(copia):
    from app.agent.misura import casi_dei_guardrail
    _guardrail(copia, comuni=["pericolo"])
    ids = {c.id for c in casi_dei_guardrail(_wiki(copia))}
    assert {"pericolo-1", "pericolo-2"} <= ids
