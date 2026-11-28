"""Le regole dal cruscotto: le comuni si accendono, quelle del pack si
scrivono con i loro casi, e l'ordine della pagina e' quello del prompt."""
from __future__ import annotations

import json
import shutil
from urllib.parse import urlencode

import pytest

from app.admin import conoscenza, il_pack
from app.admin.sicurezza import hash_password
from app.config import settings
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
UNA_REGOLA = {
    "nome": "niente-prezzi", "regola": "NON DICI I PREZZI\nRimandi al listino.",
    "casi": "quanto costa uno sciame? | listino | euro\ncosa costa l'iscrizione?",
}


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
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


def _post(client, indirizzo, **campi):
    return client.post(indirizzo, content=urlencode(campi), headers=FORM, follow_redirects=False)


def _guardrail(client) -> list[str]:
    return [r.nome for r in client.app.state.wiki_config.guardrail]


def _raw(client) -> dict:
    return json.loads((client.pack / "pack.json").read_text())


def test_accendere_pericolo_la_mette_nel_prompt_al_turno_dopo(cruscotto):
    assert "pericolo" not in _guardrail(cruscotto)
    assert _post(cruscotto, "/admin/regole/comune/pericolo", accesa="si").status_code == 303
    assert _guardrail(cruscotto)[0] == "pericolo"  # le comuni vengono prima
    assert "SE QUALCUNO E' IN PERICOLO ADESSO" in cruscotto.app.state.agent.wiki.guardrail_coda
    _post(cruscotto, "/admin/regole/comune/pericolo", accesa="no")
    assert "pericolo" not in _guardrail(cruscotto)


def test_la_destinazione_di_una_comune_resta_quando_si_spegne(cruscotto):
    url = "https://www.apicoltori.test/ascolto/"
    _post(cruscotto, "/admin/regole/comune/difficolta", accesa="si", titolo="Ascolto", url=url)
    regola = next(r for r in cruscotto.app.state.wiki_config.guardrail if r.nome == "difficolta")
    assert regola.url_rimando == url
    _post(cruscotto, "/admin/regole/comune/difficolta", accesa="no", titolo="Ascolto", url=url)
    assert "difficolta" not in _guardrail(cruscotto)
    voce = _raw(cruscotto)["guardrail"]["comuni"][0]
    assert voce["spenta"] is True and voce["rimanda"]["url"] == url
    assert "Ascolto" in cruscotto.get("/admin/regole").text
    r = _post(cruscotto, "/admin/regole/comune/difficolta", accesa="si", titolo="", url="http://non-sicuro.it")
    assert r.status_code == 200 and "https" in r.text


def test_una_regola_senza_casi_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _post(cruscotto, "/admin/regole/regola", vecchio="", **{**UNA_REGOLA, "casi": ""})
    assert r.status_code == 200 and "nessun caso" in r.text
    assert "NON DICI I PREZZI" in r.text  # cio' che si era scritto non si perde
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_una_regola_nuova_si_scrive_con_i_suoi_casi(cruscotto):
    assert _post(cruscotto, "/admin/regole/regola", vecchio="", **UNA_REGOLA).status_code == 303
    regola = _raw(cruscotto)["guardrail"]["regole"][-1]
    assert regola["casi"] == [
        {"domanda": "quanto costa uno sciame?", "deve": ["listino"], "non_deve": ["euro"]},
        {"domanda": "cosa costa l'iscrizione?"},
    ]
    assert "niente-prezzi" in _guardrail(cruscotto)
    assert il_pack.casi_da_misurare(cruscotto.pack, "niente-prezzi") == ["niente-prezzi-1", "niente-prezzi-2"]
    # Un nome gia' preso non passa.
    r = _post(cruscotto, "/admin/regole/regola", vecchio="", **{**UNA_REGOLA, "nome": "puntura"})
    assert r.status_code == 200 and "già una regola" in r.text


def test_l_ordine_salvato_e_quello_del_prompt(cruscotto):
    assert _guardrail(cruscotto) == ["puntura", "niente-diagnosi-in-apiario"]
    _post(cruscotto, "/admin/regole/sposta", nome="niente-diagnosi-in-apiario", verso="su")
    assert _guardrail(cruscotto) == ["niente-diagnosi-in-apiario", "puntura"]
    assert [r["nome"] for r in _raw(cruscotto)["guardrail"]["regole"]] == _guardrail(cruscotto)
    _post(cruscotto, "/admin/regole/togli", nome="puntura")
    assert _guardrail(cruscotto) == ["niente-diagnosi-in-apiario"]


def test_cambiare_una_regola_tiene_le_chiavi_che_la_pagina_non_mostra(cruscotto):
    raw = _raw(cruscotto)
    raw["guardrail"]["regole"][0]["//"] = "una nota di chi l'ha scritta"
    (cruscotto.pack / "pack.json").write_text(json.dumps(raw, ensure_ascii=False))
    testo = il_pack.regole(cruscotto.pack)["proprie"][0]
    campi = {"nome": "puntura", "regola": testo["regola"], "in_coda": "si", "casi": testo["casi"]}
    assert _post(cruscotto, "/admin/regole/regola", vecchio="puntura", **campi).status_code == 303
    regola = _raw(cruscotto)["guardrail"]["regole"][0]
    assert regola["//"] == "una nota di chi l'ha scritta" and regola["in_coda"] is True
    assert regola["casi"] == json.loads(PACK.joinpath("pack.json").read_text())["guardrail"]["regole"][0]["casi"]


def test_il_banco_parte_sui_casi_della_regola(cruscotto, monkeypatch):
    lanciati = []

    async def lancia(self, id, ambiente, altri=()):
        lanciati.append((id, altri))

    monkeypatch.setattr(conoscenza.Lavori, "lancia", lancia)
    r = _post(cruscotto, "/admin/regole/banco", nome="puntura")
    assert r.status_code == 303 and r.headers["location"].startswith("/admin/conoscenza")
    assert lanciati == [("banco", ("--solo", "puntura-1", "puntura-2"))]
