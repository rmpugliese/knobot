"""Il widget servito dal backend, e la sua prova nel cruscotto."""
from __future__ import annotations

import pytest

from app.admin.sicurezza import hash_password
from app.config import settings
from tests.conftest import TOKEN

BODY = {"messages": [{"role": "user", "content": "ciao"}]}
PASSWORD = "una-password-di-prova"


@pytest.fixture
def con_widget(tmp_path, monkeypatch):
    file = tmp_path / "knobot.js"
    file.write_text("window.Knobot = {init() {}};")
    monkeypatch.setenv("WIDGET_FILE", str(file))
    settings.cache_clear()
    yield file
    settings.cache_clear()


def test_il_backend_serve_il_widget(con_widget, client):
    r = client.get("/widget/knobot.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert r.headers["cache-control"] == "no-cache"
    assert "window.Knobot" in r.text


def test_senza_widget_compilato_dice_come_compilarlo(tmp_path, monkeypatch, client):
    monkeypatch.setenv("WIDGET_FILE", str(tmp_path / "manca.js"))
    settings.cache_clear()
    r = client.get("/widget/knobot.js")
    settings.cache_clear()
    assert r.status_code == 404 and "npm --prefix widget run build" in r.text


def test_la_pagina_del_backend_stesso_puo_parlare(client):
    """L'origine del backend non e' fra quelle dell'installazione, ma le sue
    pagine le scrive il backend: nessun sito altrui ci mette uno script."""
    r = client.post("/chat", json=BODY,
                    headers={"X-Installation-Token": TOKEN, "Origin": "http://testserver"})
    assert r.status_code == 200
    altro = client.post("/chat", json=BODY,
                        headers={"X-Installation-Token": TOKEN, "Origin": "http://testserver:9999"})
    assert altro.status_code == 403


def test_la_prova_del_widget_nel_cruscotto(con_widget, make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    try:
        assert client.get("/admin/widget", follow_redirects=False).status_code == 303
        client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    follow_redirects=False)
        r = client.get("/admin/widget")
        assert r.status_code == 200
        assert '<script src="/widget/knobot.js"></script>' in r.text
        # Il codice per un sito: lo script e l'installazione attiva, non quella spenta.
        assert "http://testserver/widget/knobot.js" in r.text
        assert f"data-token=&#34;{TOKEN}&#34;" in r.text  # nel <pre>, scritto come testo
        # Le altre due versioni: dentro una pagina e dentro un'applicazione.
        assert "data-container=&#34;#assistente&#34;" in r.text
        assert f"token: &#34;{TOKEN}&#34;" in r.text
        assert "Revocata" not in r.text
        assert "/admin/widget/sito?installazione=Prova" in r.text
        # La pagina finta di sito: il widget sopra, servito dal backend.
        sito = client.get("/admin/widget/sito")
        assert sito.status_code == 200
        assert '<script src="/widget/knobot.js"></script>' in sito.text
        assert '"token": "tok_prova"' in sito.text
    finally:
        client.__exit__(None, None, None)
        settings.cache_clear()
