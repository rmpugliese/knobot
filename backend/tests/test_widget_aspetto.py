"""L'aspetto del widget e l'indirizzo pubblico, dal cruscotto."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.admin import modello
from app.admin.sicurezza import hash_password
from app.config import settings
from tests.conftest import TOKEN
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    widget = tmp_path / "knobot.js"
    widget.write_text("window.Knobot = {init() {}};")
    env = tmp_path / ".env"
    env.write_text("ALTRO=resta\n")
    monkeypatch.setattr(modello, "ENV", env)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("WIDGET_FILE", str(widget))
    monkeypatch.setenv("BACKEND_URL_PUBBLICO", "")  # cosi' il valore scritto dalla rotta si toglie dopo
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


def _aspetto(client, **campi):
    corpo = "&".join(f"{k}={v.replace('#', '%23').replace(' ', '+')}" for k, v in campi.items())
    return client.post("/admin/widget/aspetto", content=corpo, headers=FORM, follow_redirects=False)


def test_l_aspetto_salvato_arriva_al_widget_senza_riavvio(cruscotto):
    r = _aspetto(cruscotto, nome="Apibot", sottotitolo="", pulsante="Chiedi",
                 colore="#1F4D2B", colore_testo="#ffffff")
    assert r.status_code == 303
    benvenuto = cruscotto.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert benvenuto["aspetto"]["nome"] == "Apibot"
    assert benvenuto["aspetto"]["colore"] == "#1f4d2b"
    assert "sottotitolo" not in benvenuto["aspetto"]  # vuoto: vale quello del widget
    assert json.loads((cruscotto.pack / "pack.json").read_text())["aspetto"]["pulsante"] == "Chiedi"


def test_un_contrasto_troppo_basso_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _aspetto(cruscotto, nome="Apibot", colore="#ffff66", colore_testo="#ffffff")
    assert r.status_code == 200 and "contrasto" in r.text and "Non salvato" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima


def test_il_codice_per_i_siti_usa_l_indirizzo_pubblico(cruscotto):
    pagina = cruscotto.get("/admin/widget").text
    assert "http://testserver/widget/knobot.js" in pagina and "non è impostato" in pagina
    r = cruscotto.post("/admin/widget/indirizzo", content="indirizzo=https://chat.esempio.it/",
                       headers=FORM, follow_redirects=False)
    assert r.status_code == 303
    assert "BACKEND_URL_PUBBLICO='https://chat.esempio.it'" in modello.ENV.read_text()
    assert "ALTRO=resta" in modello.ENV.read_text()
    pagina = cruscotto.get("/admin/widget").text
    assert "https://chat.esempio.it/widget/knobot.js" in pagina
    # Il widget di questa pagina parla con il backend da qui, non da fuori.
    assert '"apiUrl": "http://testserver"' in pagina


def test_un_indirizzo_scritto_male_non_si_salva(cruscotto):
    r = cruscotto.post("/admin/widget/indirizzo", content="indirizzo=chat.esempio.it", headers=FORM)
    assert r.status_code == 200 and "con il protocollo" in r.text
    assert "BACKEND_URL_PUBBLICO" not in modello.ENV.read_text()


def test_la_forma_del_pulsante_arriva_al_widget(cruscotto):
    r = _aspetto(cruscotto, nome="Apibot", forma="icona")
    assert r.status_code == 303
    benvenuto = cruscotto.get("/benvenuto", headers={"X-Installation-Token": TOKEN}).json()
    assert benvenuto["aspetto"]["forma"] == "icona"
    assert 'value="icona" selected' in cruscotto.get("/admin/widget").text


def test_una_forma_sconosciuta_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "pack.json").read_text()
    r = _aspetto(cruscotto, nome="Apibot", forma="stella")
    assert r.status_code == 200 and "aspetto.forma" in r.text
    assert (cruscotto.pack / "pack.json").read_text() == prima
