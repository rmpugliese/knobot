"""Cosa manca agli avvisi del chatbot: avvertenza, privacy, dove girano i modelli."""
from __future__ import annotations

import json
import os
from dataclasses import replace

import pytest

from app import pack as comando
from app.avvisi import mancanti
from app.config import Settings, settings
from app.wiki.config import WikiConfig
from tests.conftest import TOKEN
from tests.pacco import PACK


@pytest.fixture
def modelli(tmp_path, monkeypatch):
    file = tmp_path / "modelli.json"
    file.write_text(json.dumps({
        "dice": {"base_url": "http://127.0.0.1:9/v1", "fornitore": "Noi", "paese": "Italia"},
        "tace": {"base_url": "http://127.0.0.1:9/v1"},
    }))
    monkeypatch.setenv("MODELLI_FILE", str(file))
    monkeypatch.setenv("MODELLO_WIKI", "")
    monkeypatch.setenv("MODELLO", "dice")
    settings.cache_clear()
    yield
    settings.cache_clear()


def _config(**altro):
    return Settings(**{"modello": "dice", "modello_wiki": "", **altro})


def test_un_pack_compilato_con_un_profilo_che_dice_dove_non_manca_niente(modelli):
    assert mancanti(WikiConfig.load(PACK / "pack.json"), _config()) == []


def test_ogni_avviso_vuoto_ha_la_sua_riga(modelli):
    wiki = replace(WikiConfig.load(PACK / "pack.json"), avvertenza="", informazioni={})
    testi = [m.testo for m in mancanti(wiki, _config())]
    assert len(testi) == 3
    assert "avvertenza" in testi[0] and "informativa breve" in testi[1] and "collegamento" in testi[2]
    assert all(m.link == "/admin/chatbot#avvisi" for m in mancanti(wiki, _config()))


def test_un_profilo_in_uso_che_non_dice_dove_gira(modelli):
    wiki = WikiConfig.load(PACK / "pack.json")
    m = mancanti(wiki, _config(modello_wiki="tace"))
    assert [x.link for x in m] == ["/admin/modello#tace"] and "della wiki" in m[0].testo
    m = mancanti(wiki, _config(modello=""))
    assert len(m) == 1 and "non ha un profilo" in m[0].testo and m[0].link == "/admin/modello"


def test_il_controllo_li_dice_ma_il_pack_passa(modelli, tmp_path, capsys):
    import shutil
    copia = tmp_path / "pack"
    shutil.copytree(PACK, copia)
    raw = json.loads((copia / "pack.json").read_text())
    raw["informazioni"] = {}
    (copia / "pack.json").write_text(json.dumps(raw, ensure_ascii=False))
    assert comando.main(["controlla", str(copia)]) == 0
    uscita = capsys.readouterr().out
    assert "prima di pubblicare: l'informativa breve è vuota" in uscita and "nessun problema" in uscita


# ---------- il widget: /benvenuto e la salute ----------

@pytest.fixture
def servizio(modelli, make_client, monkeypatch):
    monkeypatch.setenv("PACK_DIR", str(PACK))
    client = make_client()
    yield client
    client.__exit__(None, None, None)


def test_il_benvenuto_porta_le_informazioni_e_dove_girano_i_modelli(servizio):
    dati = servizio.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert dati["informazioni"]["privacy"].startswith("Le domande e le risposte")
    assert dati["informazioni"]["privacy_link"] == "https://www.apicoltori.test/privacy/"
    assert dati["informazioni"]["altro"] == ""
    assert dati["modelli"] == [{"uso": "chatbot", "fornitore": "Noi", "paese": "Italia"}]
    # Il profilo, il suo indirizzo e la chiave non escono.
    assert "127.0.0.1" not in json.dumps(dati) and "dice" not in json.dumps(dati["modelli"])


def test_cambiando_il_profilo_della_wiki_il_widget_lo_dice_alla_volta_dopo(servizio, monkeypatch):
    monkeypatch.setenv("MODELLO_WIKI", "tace")
    settings.cache_clear()
    dati = servizio.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    # La wiki ha un profilo che non dice dove: c'e', vuoto, e il widget lo salta.
    assert dati["modelli"][1] == {"uso": "wiki", "fornitore": "", "paese": ""}
    file = os.environ["MODELLI_FILE"]
    profili = json.loads(open(file).read())
    profili["tace"].update(fornitore="Altri", paese="Francia (UE)")
    open(file, "w").write(json.dumps(profili))
    dati = servizio.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert dati["modelli"][1] == {"uso": "wiki", "fornitore": "Altri", "paese": "Francia (UE)"}


def test_un_collegamento_con_il_segnaposto_non_diventa_un_collegamento(servizio):
    wiki = servizio.app.state.wiki_config
    servizio.app.state.wiki_config = replace(
        wiki, informazioni={"privacy": "x", "privacy_link": "https://[[sito]]/privacy"})
    dati = servizio.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert dati["informazioni"]["privacy_link"] == ""


def test_la_salute_mostra_le_informazioni_per_intero(servizio):
    salute = servizio.get("/health").json()
    assert salute["informazioni"]["privacy_link"] == "https://www.apicoltori.test/privacy/"
    assert salute["modelli"][0]["fornitore"] == "Noi"
