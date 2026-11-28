"""Un pack copiato dal modello si riempie dal cruscotto: le parti che prima
costringevano ad aprire un file (redazione, vocabolario, casi del banco)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.admin import il_pack
from app.admin.sicurezza import hash_password
from app.config import settings

MODELLO = Path(__file__).resolve().parents[2] / "packs" / "modello"
PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "nuovo"
    shutil.copytree(MODELLO, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("MCP_SCALDA", "false")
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
    return client.post(indirizzo, data=campi, headers=FORM, follow_redirects=False)


def test_ogni_parte_da_riempire_ha_la_sua_pagina(cruscotto):
    mancano = [d for d in il_pack.da_riempire(cruscotto.pack) if not d.link]
    assert mancano == []
    for d in il_pack.da_riempire(cruscotto.pack):
        assert cruscotto.get(d.link.split("#")[0]).status_code == 200, d.link


def test_la_redazione_si_scrive_dal_cruscotto(cruscotto):
    pagina = cruscotto.get("/admin/conoscenza/redazione").text
    assert "prompts/wiki/racconto.md" in pagina and "testimonianza, istituzionale" in pagina
    r = _post(cruscotto, "/admin/conoscenza/redazione",
              opera="la wiki di Perl Consulting, letta da chi cerca un consulente",
              **{"file:prompts/wiki/racconto.md": "Curi i racconti dei clienti di Perl Consulting."})
    assert r.status_code == 303
    raw = json.loads((cruscotto.pack / "pack.json").read_text())
    assert raw["redazione"]["opera"].startswith("la wiki di Perl Consulting")
    assert (cruscotto.pack / "prompts/wiki/racconto.md").read_text() == "Curi i racconti dei clienti di Perl Consulting.\n"
    assert cruscotto.app.state.wiki_config.redazione.opera.startswith("la wiki di Perl")


def test_la_redazione_non_scrive_file_non_dichiarati(cruscotto):
    r = _post(cruscotto, "/admin/conoscenza/redazione", **{"file:../fuori.md": "no"})
    assert r.status_code == 200 and "non è un file di redazione" in r.text
    assert not (cruscotto.pack.parent / "fuori.md").exists()


def test_il_vocabolario(cruscotto):
    assert _post(cruscotto, "/admin/chatbot/vocabolario", vocabolario="Perl Consulting\nperlconsulting.it\n\nPerl Consulting").status_code == 303
    assert json.loads((cruscotto.pack / "pack.json").read_text())["vocabolario"] == ["Perl Consulting", "perlconsulting.it"]
    r = _post(cruscotto, "/admin/chatbot/vocabolario", vocabolario="  \n")
    assert r.status_code == 200 and "almeno una parola" in r.text


def test_i_casi_del_banco(cruscotto):
    testo = "# Casi\n\n- chi-siete | chi siete? | nessuno | chi-siamo | | la pagina istituzionale\n"
    assert _post(cruscotto, "/admin/casi", testo=testo).status_code == 303
    assert (cruscotto.pack / "casi.md").read_text() == testo
    assert "Salvati: 1 casi" in cruscotto.get("/admin/casi?fatto=salvati").text
    prima = (cruscotto.pack / "casi.md").read_text()
    r = _post(cruscotto, "/admin/casi", testo="- Senza Id | domanda\n")
    assert r.status_code == 200 and "non è un caso" in r.text
    assert (cruscotto.pack / "casi.md").read_text() == prima
