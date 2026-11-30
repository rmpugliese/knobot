"""La prima configurazione dal browser: un contenitore con la cartella dati
vuota, un codice d'accesso nel log, e una pagina che salva tutto o niente."""
from __future__ import annotations

import json
import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.admin import modello
from app.archivio import archivia
from app.config import settings
from app.main import create_app
from tests.pacco import PACK

PAGINA = "/admin/prima-configurazione"
PASSWORD = "una-password-lunga-di-prova"
CHIAVE = "chiave-segretissima-di-prova"


@pytest.fixture
def vuoto(tmp_path, monkeypatch, caplog):
    """Il contenitore appena acceso: una cartella dati e nient'altro."""
    for nome in ("PACK_DIR", "LOG_DIR", "INSTALLATIONS_FILE", "MODELLI_FILE", "MODELLO", "MODELLO_WIKI",
                 "ADMIN_UTENTE", "ADMIN_PASSWORD_HASH", "ADMIN_SEGRETO", "MISTRAL_API_KEY",
                 "BACKEND_URL_PUBBLICO"):
        monkeypatch.delenv(nome, raising=False)
    dati = tmp_path / "dati"
    monkeypatch.setenv("KNOBOT_DATI", str(dati))
    provati: list[tuple[str, str]] = []

    async def prova_finta(nome, client=None):
        provati.append((nome, __import__("os").environ.get("MISTRAL_API_KEY", "")))
        return {"ok": True, "secondi": 0.1, "risposta": "ok"}

    monkeypatch.setattr(modello, "prova", prova_finta)
    settings.cache_clear()
    caplog.set_level(logging.INFO, logger="knobot")
    app = create_app()
    riavvii: list[int] = []
    app.state.riavvia = lambda: riavvii.append(1)
    client = TestClient(app, base_url="https://chat.miosito.it")
    client.__enter__()
    client.dati = dati
    client.riavvii = riavvii
    client.provati = provati
    client.archivio = tmp_path / "pack.zip"
    archivia(PACK, client.archivio)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _codice(caplog) -> str:
    tutte = caplog.get_records("setup") + caplog.records
    righe = [r.getMessage() for r in tutte if "Codice d'accesso" in r.getMessage()]
    return re.search(r"Codice d'accesso: (\S+)", righe[-1]).group(1)


def _manda(client, codice, archivio=None, **campi):
    dati = {"codice": codice, "utente": "roberto", "password": PASSWORD, "conferma": PASSWORD,
            "profilo": "mistral", "chiave": CHIAVE, "origine": "https://www.miosito.it", **campi}
    file = {"pack": ("pack.zip", (archivio or client.archivio).read_bytes(), "application/zip")}
    return client.post(PAGINA, data=dati, files=file)


def _niente_salvato(dati):
    assert not (dati / "config" / ".env").exists()
    assert not (dati / "config" / "installations.json").exists()
    assert not list((dati / "pack").iterdir())


def test_acceso_vuoto_c_e_solo_la_prima_configurazione(vuoto, caplog):
    assert re.fullmatch(r"[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}", _codice(caplog))
    r = vuoto.get("/admin", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == PAGINA
    assert "Prima configurazione" in vuoto.get(PAGINA).text
    assert vuoto.get("/health").status_code == 503
    assert vuoto.post("/chat", json={"messages": [{"role": "user", "content": "x"}]}).status_code == 503
    assert vuoto.get("/admin/static/stile.css").status_code == 200


def test_la_risposta_dichiara_utf8_per_le_lettere_accentate(vuoto):
    """Senza charset, il browser che apre /health mostra «Ã¨» al posto di «è»."""
    risposta = vuoto.get("/health")
    assert risposta.headers["content-type"] == "application/json; charset=utf-8"
    assert "non è ancora configurato" in risposta.json()["messaggio"]


def test_con_il_codice_sbagliato_non_si_salva_niente(vuoto):
    r = _manda(vuoto, "0000-0000-0000")
    assert "non è quello del log" in r.text
    _niente_salvato(vuoto.dati)
    assert vuoto.riavvii == []


def test_con_il_codice_giusto_si_salva_tutto_e_si_riparte(vuoto, caplog):
    r = _manda(vuoto, _codice(caplog))
    assert r.status_code == 200 and "Fatto" in r.text
    config = vuoto.dati / "config"
    env = (config / ".env").read_text()
    assert "ADMIN_UTENTE='roberto'" in env and "MODELLO='mistral'" in env
    assert PASSWORD not in env and "ADMIN_PASSWORD_HASH=" in env
    assert f"MISTRAL_API_KEY='{CHIAVE}'" in env
    assert "BACKEND_URL_PUBBLICO='https://chat.miosito.it'" in env
    assert (config / ".env").stat().st_mode & 0o777 == 0o600
    (installazione,) = json.loads((config / "installations.json").read_text())["installations"]
    assert installazione["origins"] == ["https://www.miosito.it"]
    assert installazione["token"] in r.text and "https://chat.miosito.it/widget/knobot.js" in r.text
    assert (vuoto.dati / "pack" / "pack.json").is_file()
    assert "Il controllo" in r.text and "passa il controllo di forma" in r.text
    # Il modello e' stato provato con la chiave data, e la chiave non resta
    # nell'ambiente del processo.
    assert vuoto.provati == [("mistral", CHIAVE)]
    assert "MISTRAL_API_KEY" not in __import__("os").environ
    assert vuoto.riavvii == [1]
    # Fatta, la pagina non si rifa'.
    assert "sta ripartendo" in vuoto.get(PAGINA).text
    assert _manda(vuoto, _codice(caplog)).status_code == 404
    # Nel log il codice, e nessun segreto.
    tutto = "\n".join(r.getMessage() for r in caplog.get_records("setup") + caplog.records)
    assert PASSWORD not in tutto and CHIAVE not in tutto


@pytest.mark.parametrize("campi, motivo", [
    ({"password": "corta", "conferma": "corta"}, "almeno 12 caratteri"),
    ({"conferma": "un-altra-password-lunga"}, "non coincidono"),
    ({"origine": "http://www.miosito.it"}, "https://"),
    ({"chiave": ""}, "vuole la sua chiave"),
    ({"profilo": "non-esiste"}, "Scegli il profilo"),
])
def test_un_campo_sbagliato_fa_ripetere_e_non_salva(vuoto, caplog, campi, motivo):
    r = _manda(vuoto, _codice(caplog), **campi)
    assert motivo in r.text and "Fatto" not in r.text
    assert PASSWORD not in r.text and CHIAVE not in r.text      # non si riscrivono
    _niente_salvato(vuoto.dati)
    assert vuoto.riavvii == []


def test_un_pack_sbagliato_non_salva_niente(vuoto, caplog, tmp_path):
    rotto = tmp_path / "rotto.zip"
    rotto.write_text("non sono uno zip")
    r = _manda(vuoto, _codice(caplog), archivio=rotto)
    assert "Il pack non si installa" in r.text
    _niente_salvato(vuoto.dati)


def test_un_modello_che_non_risponde_non_salva_niente(vuoto, caplog, monkeypatch):
    async def giu(nome, client=None):
        return {"ok": False, "errore": "401 chiave non valida"}

    monkeypatch.setattr(modello, "prova", giu)
    r = _manda(vuoto, _codice(caplog))
    assert "non risponde: 401 chiave non valida" in r.text
    _niente_salvato(vuoto.dati)


def test_senza_cartella_dati_la_pagina_non_c_e(make_client):
    c = make_client()
    try:
        assert c.get(PAGINA).status_code == 404
    finally:
        c.__exit__(None, None, None)


def test_dopo_il_riavvio_il_servizio_parte_dalla_configurazione_salvata(vuoto, caplog, monkeypatch):
    _manda(vuoto, _codice(caplog))
    vuoto.__exit__(None, None, None)
    settings.cache_clear()
    app = create_app()
    with TestClient(app) as c:
        assert not getattr(app.state, "in_configurazione", False)
        assert c.get("/health").json()["status"] == "ok"
        assert c.get(PAGINA).status_code == 404
        assert c.get("/admin/accesso").status_code == 200
    vuoto.__enter__()
