"""La cartella dati di un'installazione (`KNOBOT_DATI`): configurazione, pack
e log in un posto solo, che il cruscotto scrive e che resta fra un riavvio e
l'altro del contenitore."""
from __future__ import annotations

import shutil

import pytest

from app import config as configurazione
from app.admin import modello
from app.admin.sicurezza import hash_password
from app.config import ROOT, Settings, env_file, prepara_cartella_dati, settings
from tests.pacco import PACK

DATI_DA_PULIRE = ("PACK_DIR", "LOG_DIR", "MODELLI_FILE", "INSTALLATIONS_FILE",
                  "MODELLO", "MODELLO_WIKI", "ADMIN_UTENTE", "ADMIN_PASSWORD_HASH", "ADMIN_SEGRETO")


@pytest.fixture
def dati(tmp_path, monkeypatch):
    for nome in DATI_DA_PULIRE:
        monkeypatch.delenv(nome, raising=False)
    cartella = tmp_path / "dati"
    monkeypatch.setenv("KNOBOT_DATI", str(cartella))
    settings.cache_clear()
    yield cartella
    settings.cache_clear()


def test_senza_cartella_dati_tutto_resta_dove_stava(monkeypatch):
    monkeypatch.delenv("KNOBOT_DATI", raising=False)
    assert configurazione.cartella_dati() is None
    assert env_file() == ROOT / ".env"


def test_al_primo_avvio_la_cartella_si_prepara_con_i_profili_del_motore(dati):
    prepara_cartella_dati()
    assert {p.name for p in dati.iterdir()} == {"config", "pack", "logs"}
    copiati = (dati / "config" / "modelli.json").read_text(encoding="utf-8")
    assert copiati == (ROOT / "modelli.json").read_text(encoding="utf-8")
    # Al secondo avvio i profili cambiati dal cruscotto restano.
    (dati / "config" / "modelli.json").write_text("{}", encoding="utf-8")
    prepara_cartella_dati()
    assert (dati / "config" / "modelli.json").read_text(encoding="utf-8") == "{}"


def test_con_la_cartella_dati_configurazione_pack_e_log_stanno_li(dati):
    prepara_cartella_dati()
    c = Settings()
    assert env_file() == dati / "config" / ".env"
    assert c.modelli_file == dati / "config" / "modelli.json"
    assert c.installations_path == dati / "config" / "installations.json"
    assert c.log_path == dati / "logs"
    assert c.pack_dir == str(dati / "pack")


def test_il_env_della_cartella_dati_si_legge(dati):
    prepara_cartella_dati()
    (dati / "config" / ".env").write_text("ADMIN_UTENTE=dalla-cartella\nLOG_GIORNI=7\n", encoding="utf-8")
    c = Settings()
    assert c.admin_utente == "dalla-cartella" and c.log_giorni == 7
    assert configurazione._variabile("ADMIN_UTENTE") == "dalla-cartella"


def test_una_variabile_esplicita_vince_sulla_cartella_dati(dati, monkeypatch, tmp_path):
    monkeypatch.setenv("PACK_DIR", str(PACK))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "altrove"))
    c = Settings()
    assert c.pack_dir == str(PACK) and c.log_path == tmp_path / "altrove"


def test_il_cruscotto_riscrive_il_env_dentro_la_cartella(dati, monkeypatch):
    """La sostituzione atomica di un file in una cartella montata funziona;
    quella di un file montato da solo no, ed e' per questo che c'e' la
    cartella."""
    prepara_cartella_dati()
    env = env_file()
    env.write_text("ALTRO=resta\n", encoding="utf-8")
    env.chmod(0o600)
    modello.scrivi_variabile(env, "MODELLO", "prova")
    assert env.read_text(encoding="utf-8") == "ALTRO=resta\nMODELLO='prova'\n"
    assert env.stat().st_mode & 0o777 == 0o600
    assert not list((dati / "config").glob(".*.nuovo"))


def test_il_servizio_parte_dalla_cartella_dati(dati, make_client):
    prepara_cartella_dati()
    # Configurata: senza le credenziali del cruscotto sarebbe la prima
    # configurazione (test_prima_configurazione.py).
    (dati / "config" / ".env").write_text(
        f"ADMIN_UTENTE=roberto\nADMIN_PASSWORD_HASH={hash_password('una-password-di-prova')}\n"
        "ADMIN_SEGRETO=segreto\n", encoding="utf-8")
    shutil.copytree(PACK, dati / "pack", dirs_exist_ok=True)
    shutil.copy(ROOT / "installations.example.json", dati / "config" / "installations.json")
    c = make_client()
    try:
        assert c.app.state.pack.resolve() == (dati / "pack").resolve()
        assert c.get("/health").json()["status"] == "ok"
    finally:
        c.__exit__(None, None, None)


# ---------- dietro il proxy ----------

def test_dietro_un_proxy_in_https_il_cookie_del_cruscotto_e_sicuro(make_client, monkeypatch):
    """Nel contenitore uvicorn gira con --proxy-headers: lo schema della
    richiesta e' quello che dice il proxy, e il cookie esce `Secure`."""
    from fastapi.testclient import TestClient
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("una-password-di-prova"))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    c = make_client()
    try:
        dietro = TestClient(ProxyHeadersMiddleware(c.app, trusted_hosts="*"))
        corpo = "utente=roberto&password=una-password-di-prova"
        modulo = {"Content-Type": "application/x-www-form-urlencoded"}
        r = dietro.post("/admin/accesso", content=corpo, follow_redirects=False,
                        headers={**modulo, "X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"})
        assert r.status_code == 303 and "secure" in r.headers["set-cookie"].lower()
        # Senza il proxy che dice https, niente Secure: e' sviluppo.
        r = c.post("/admin/accesso", content=corpo, headers=modulo, follow_redirects=False)
        assert "secure" not in r.headers["set-cookie"].lower()
    finally:
        c.__exit__(None, None, None)
        settings.cache_clear()
