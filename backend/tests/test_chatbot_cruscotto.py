"""Il chatbot dal cruscotto: saluto, avvertenza, ripiego, lingua, e cosa
resta da riempire in un pack nuovo."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.admin import il_pack
from app.admin.sicurezza import hash_password
from app.config import settings
from app.pack import forma
from tests.conftest import TOKEN
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
MODELLO = Path(__file__).resolve().parents[2] / "packs" / "modello"


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                headers=FORM, follow_redirects=False)
    client.pack = pack
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _testi(client, **campi):
    corpo = "&".join(f"{k}={v.replace(' ', '+')}" for k, v in campi.items())
    return client.post("/admin/chatbot/testi", content=corpo, headers=FORM, follow_redirects=False)


def test_il_saluto_cambiato_arriva_al_widget_senza_riavvio(cruscotto):
    r = _testi(cruscotto, saluto="Buongiorno dalle api.", ripiego="Riprova.", predefinita="en")
    assert r.status_code == 303
    benvenuto = cruscotto.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert benvenuto["saluto"] == "Buongiorno dalle api."
    assert "intelligenza artificiale" in benvenuto["avvertenza"]   # i testi non la toccano: sta negli avvisi
    stato = cruscotto.app.state
    assert stato.wiki_config.ripiego == "Riprova." and stato.wiki_config.lingue.predefinita == "en"
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert raw["lingue"]["predefinita"] == "en" and "it" in raw["lingue"]["parole"]


def test_una_lingua_senza_parole_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _testi(cruscotto, saluto="Ciao.", ripiego="", predefinita="ja")
    assert r.status_code == 200 and "Non salvato" in r.text and "lingue.predefinita" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_la_pagina_mostra_i_testi_e_niente_da_riempire(cruscotto):
    pagina = cruscotto.get("/admin/chatbot").text
    assert "Chiedimi pure qualcosa sulle api" in pagina
    assert "Cosa resta da riempire" not in pagina
    assert "da riempire" not in cruscotto.get("/admin").text


def test_un_pack_copiato_dal_modello_elenca_cosa_resta_da_riempire(tmp_path):
    pack = tmp_path / "nuovo"
    shutil.copytree(MODELLO, pack)
    parti = il_pack.da_riempire(pack)
    dove = {(p.file, p.dove) for p in parti}
    assert {("pack.json", "saluto"), ("pack.json", "aspetto.nome"), ("sources.json", "site")} <= dove
    assert any(p.file == "prompts/sistema.md" and p.link == "/admin/prompt" for p in parti)
    # I commenti «//» spiegano i segnaposto, non lo sono.
    assert not any(p.dove.startswith("//") or p.testo == "e" for p in parti)
    assert {("pack.json", "informazioni.privacy"), ("pack.json", "informazioni.privacy_link")} <= dove
    assert all(p.link == "/admin/chatbot#avvisi" for p in parti if p.dove.startswith("informazioni"))
    saluto = next(p for p in parti if p.dove == "saluto")
    assert saluto.link == "/admin/chatbot#testi" and saluto.testo == "di cosa si occupa il sito"


def test_un_pack_completo_non_ha_niente_da_riempire():
    assert il_pack.da_riempire(PACK) == []
    assert forma(PACK) == []


def test_un_parametro_fuori_dai_limiti_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = cruscotto.post("/admin/chatbot/parametri", headers=FORM,
                       content="ricerca.pagine_in_contesto=40&limiti.caratteri_max_sezione=tanti")
    assert r.status_code == 200 and "va da 1 a 15" in r.text and "non è un numero" in r.text
    assert 'value="40"' in r.text  # cio' che si era scritto resta
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_le_pagine_per_risposta_valgono_al_turno_dopo(cruscotto):
    stato = cruscotto.app.state
    assert stato.recupero.wiki.pagine_in_contesto == 5
    r = cruscotto.post("/admin/chatbot/parametri", headers=FORM, follow_redirects=False,
                       content="ricerca.pagine_in_contesto=2&limiti.caratteri_max_sezione=1400")
    assert r.status_code == 303
    # Il recupero, che sceglie le pagine, ha la configurazione nuova: senza
    # riavviare, la prossima domanda ne legge due.
    assert stato.agent.recupero.wiki.pagine_in_contesto == 2
    assert stato.agent.recupero is stato.recupero
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert raw["ricerca"]["pagine_in_contesto"] == 2 and "parole_vuote" in raw["ricerca"]


def _sinonimi(client, testo):
    from urllib.parse import urlencode
    return client.post("/admin/chatbot/sinonimi", content=urlencode({"sinonimi": testo}),
                       headers=FORM, follow_redirects=False)


def test_i_sinonimi_salvati_valgono_al_turno_dopo(cruscotto):
    stato = cruscotto.app.state
    assert "siete: siamo" in cruscotto.get("/admin/chatbot").text
    assert not stato.recupero.wiki.sinonimi.get("acaro")
    r = _sinonimi(cruscotto, il_pack.sinonimi(cruscotto.pack) + "\nAcaro: varroa, parassita\n")
    assert r.status_code == 303
    assert stato.agent.recupero.wiki.sinonimi["acaro"] == ("varroa", "parassita")
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert raw["ricerca"]["sinonimi"]["acaro"] == ["varroa", "parassita"]
    assert "//sinonimi" in raw["ricerca"] and forma(cruscotto.pack) == []


def test_un_sinonimo_scritto_male_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _sinonimi(cruscotto, "siete siamo\nchi siete: siamo")
    assert r.status_code == 200 and "Non salvato" in r.text
    assert "riga 1" in r.text and "parola sola" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_senza_sinonimi_la_chiave_se_ne_va(cruscotto):
    assert _sinonimi(cruscotto, "").status_code == 303
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert "sinonimi" not in raw["ricerca"]


def _avvisi(client, **campi):
    from urllib.parse import urlencode
    return client.post("/admin/chatbot/avvisi", content=urlencode(campi), headers=FORM, follow_redirects=False)


def test_gli_avvisi_si_scrivono_dalla_pagina(cruscotto):
    pagina = cruscotto.get("/admin/chatbot").text
    assert 'id="avvisi"' in pagina and "articolo 50" in pagina and "per 90 giorni" in pagina
    assert "privacy@apicoltori.test" in pagina                       # il testo del pack
    r = _avvisi(cruscotto, avvertenza="È un'intelligenza artificiale: può sbagliare.",
                privacy="Si conservano 30 giorni.", privacy_link="https://www.apicoltori.test/p/", altro="")
    assert r.status_code == 303
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert raw["avvertenza"] == "È un'intelligenza artificiale: può sbagliare."
    assert raw["informazioni"]["privacy"] == "Si conservano 30 giorni." and "altro" not in raw["informazioni"]
    assert raw["informazioni"]["//"].startswith("La pagina «Informazioni")   # il commento resta
    w = cruscotto.app.state.wiki_config
    assert w.informazioni == {"privacy": "Si conservano 30 giorni.", "privacy_link": "https://www.apicoltori.test/p/"}
    assert w.avvertenza.startswith("È un'intelligenza")


@pytest.mark.parametrize("link", ["www.sito.it/privacy", "privacy", "https://", "javascript:alert(1)"])
def test_un_collegamento_che_non_e_un_indirizzo_non_si_salva(cruscotto, link):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _avvisi(cruscotto, avvertenza="x", privacy="y", privacy_link=link)
    assert r.status_code == 200 and "non è un indirizzo intero" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_la_pagina_dice_dove_girano_i_modelli_o_che_manca(cruscotto):
    pagina = cruscotto.get("/admin/chatbot").text
    assert "Dove girano i modelli" in pagina and "/admin/modello" in pagina


def test_la_home_dice_gli_avvisi_che_mancano(cruscotto):
    r = _avvisi(cruscotto, avvertenza="", privacy="", privacy_link="", altro="")
    assert r.status_code == 303                                  # vuoti si salvano
    home = cruscotto.get("/admin").text
    assert "Prima di pubblicare il chatbot" in home and "l&#39;avvertenza è vuota" in home
    assert 'href="/admin/chatbot#avvisi"' in home


def _con_domande(client, domande: str):
    from urllib.parse import urlencode
    corpo = urlencode({"saluto": "Ciao.", "ripiego": "", "domande": domande})
    return client.post("/admin/chatbot/testi", content=corpo, headers=FORM, follow_redirects=False)


def test_le_domande_iniziali_arrivano_al_widget_e_si_tolgono(cruscotto):
    r = _con_domande(cruscotto, "Cosa mangiano le api?\r\n\r\n  Come nasce il miele?  \r\n")
    assert r.status_code == 303
    benvenuto = cruscotto.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert benvenuto["domande"] == ["Cosa mangiano le api?", "Come nasce il miele?"]
    assert "Come nasce il miele?" in cruscotto.get("/admin/chatbot").text
    # Vuote: la voce sparisce dal pack, e il widget mostra solo il saluto.
    assert _con_domande(cruscotto, "").status_code == 303
    assert "domande" not in json.loads((cruscotto.pack / "pack.json").read_text())
    assert cruscotto.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()["domande"] == []


def test_troppe_domande_o_ripetute_non_si_salvano(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _con_domande(cruscotto, "\n".join(f"Domanda {i}?" for i in range(5)))
    assert r.status_code == 200 and "al massimo 4" in r.text
    r = _con_domande(cruscotto, "Cosa mangiano le api?\ncosa mangiano le api?")
    assert r.status_code == 200 and "ripetuta" in r.text
    r = _con_domande(cruscotto, "a" * 121)
    assert r.status_code == 200 and "120 caratteri" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima
