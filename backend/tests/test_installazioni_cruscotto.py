"""Le installazioni dal cruscotto: si scrivono, valgono subito, anche per CORS."""
from __future__ import annotations

import json

import pytest

from app.admin.sicurezza import hash_password
from app.config import settings
from app.installations import InstallationRegistry, InstallazioneNonValida
from tests.conftest import TOKEN

PASSWORD = "una-password-di-prova"
BODY = {"messages": [{"role": "user", "content": "ciao"}]}
NUOVA = "https://nuovo.esempio.it"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def cruscotto(make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                headers=FORM, follow_redirects=False)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _registro(client) -> InstallationRegistry:
    return client.app.state.installations


def _preflight(client, origine):
    return client.options("/chat", headers={
        "Origin": origine, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-installation-token",
    })


def test_il_registro_si_scrive_senza_perdere_le_chiavi_che_non_usa(tmp_path):
    file = tmp_path / "installations.json"
    file.write_text(json.dumps({"//": "commento", "installations": [
        {"token": "t1", "name": "Uno", "origins": ["https://uno.it"], "pack": "default"}]}))
    registro = InstallationRegistry(file)
    registro.load()
    nuova = registro.crea("Due", ["https://due.it/", "https://due.it "], 30)
    dati = json.loads(file.read_text())
    assert dati["//"] == "commento" and dati["installations"][0]["pack"] == "default"
    assert nuova.token.startswith("knobot_due_") and nuova.origins == ("https://due.it",)
    assert [p.name for p in tmp_path.iterdir()] == ["installations.json"]  # nessun provvisorio


@pytest.mark.parametrize("origini, quota", [
    (["www.sito.it"], 20), (["https://sito.it/pagina"], 20), (["ftp://sito.it"], 20), ([], 20), (["https://sito.it"], 0),
])
def test_un_installazione_scritta_male_non_si_salva(tmp_path, origini, quota):
    registro = InstallationRegistry(tmp_path / "installations.json")
    registro.load()
    with pytest.raises(InstallazioneNonValida):
        registro.crea("Sito", origini, quota)
    assert not (tmp_path / "installations.json").exists()


def test_creata_dal_cruscotto_risponde_subito_dalla_sua_origine(cruscotto):
    assert _preflight(cruscotto, NUOVA).status_code == 400
    r = cruscotto.post("/admin/installazioni", headers=FORM, follow_redirects=False,
                       content=f"nome=Nuovo&origini={NUOVA}&quota=10")
    assert r.status_code == 303
    nuova = next(i for i in _registro(cruscotto).tutte if i.name == "Nuovo")
    pre = _preflight(cruscotto, NUOVA)
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == NUOVA
    chat = cruscotto.post("/chat", json=BODY, headers={"X-Installation-Token": nuova.token, "Origin": NUOVA})
    assert chat.status_code == 200
    assert chat.headers["access-control-allow-origin"] == NUOVA


def test_spenta_e_rifiutata_e_un_origine_tolta_non_passa(cruscotto):
    registro = _registro(cruscotto)
    vecchia = next(i for i in registro.tutte if i.token == TOKEN)
    origine = vecchia.origins[0]
    assert _preflight(cruscotto, origine).status_code == 200

    cruscotto.post("/admin/installazioni/cambia", headers=FORM, follow_redirects=False,
                   content=f"token={TOKEN}&nome={vecchia.name}&origini=https://altro.it&quota=5")
    assert _preflight(cruscotto, origine).status_code == 400
    assert registro.find(TOKEN).rate_limit_per_minute == 5

    cruscotto.post("/admin/installazioni/accesa", headers=FORM, follow_redirects=False,
                   content=f"token={TOKEN}&acceso=no")
    r = cruscotto.post("/chat", json=BODY, headers={"X-Installation-Token": TOKEN})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "token_disabled"


def test_la_pagina_dice_l_errore_e_non_salva(cruscotto):
    prima = len(_registro(cruscotto).tutte)
    r = cruscotto.post("/admin/installazioni", headers=FORM,
                       content="nome=Rotto&origini=www.sito.it&quota=10")
    assert r.status_code == 200 and "senza percorso" in r.text
    assert len(_registro(cruscotto).tutte) == prima
    assert TOKEN in cruscotto.get("/admin/installazioni").text
