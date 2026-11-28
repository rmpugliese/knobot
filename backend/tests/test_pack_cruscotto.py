"""Il pack intero dal cruscotto: scaricarlo, e importarne uno nuovo sul
server."""
from __future__ import annotations

import io
import json
import shutil
import zipfile

import pytest

from app.admin.sicurezza import hash_password
from app.archivio import archivia
from app.config import settings
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def _entra(client):
    client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                headers=FORM, follow_redirects=False)


@pytest.fixture
def server(tmp_path, make_client, monkeypatch):
    """Un'installazione con la cartella dati, come nel contenitore."""
    for nome in ("PACK_DIR", "LOG_DIR", "MODELLI_FILE"):
        monkeypatch.delenv(nome, raising=False)
    dati = tmp_path / "dati"
    monkeypatch.setenv("KNOBOT_DATI", str(dati))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    shutil.copytree(PACK, dati / "pack")
    settings.cache_clear()
    client = make_client()
    riavvii: list[int] = []
    client.app.state.riavvia = lambda: riavvii.append(1)
    _entra(client)
    client.dati, client.riavvii = dati, riavvii
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _nuovo(tmp_path, saluto="Ciao dal pack nuovo."):
    copia = tmp_path / "pack-nuovo"
    shutil.copytree(PACK, copia)
    raw = json.loads((copia / "pack.json").read_text())
    raw["saluto"] = saluto
    (copia / "pack.json").write_text(json.dumps(raw, ensure_ascii=False))
    archivio = tmp_path / "nuovo.zip"
    archivia(copia, archivio)
    return archivio


def test_il_pack_si_scarica_con_la_wiki(server):
    r = server.get("/admin/pack.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        nomi = z.namelist()
    assert "pack/pack.json" in nomi and any(n.startswith("pack/wiki/") for n in nomi)


def test_senza_accesso_non_si_scarica(make_client):
    c = make_client()
    try:
        assert c.get("/admin/pack.zip", follow_redirects=False).status_code == 303
    finally:
        c.__exit__(None, None, None)


def test_un_pack_nuovo_si_importa_e_il_servizio_riparte(server, tmp_path):
    r = server.post("/admin/chatbot/pack",
                    files={"pack": ("nuovo.zip", _nuovo(tmp_path).read_bytes(), "application/zip")})
    assert r.status_code == 200 and "Il pack nuovo è installato" in r.text
    assert json.loads((server.dati / "pack" / "pack.json").read_text())["saluto"] == "Ciao dal pack nuovo."
    # Il pack di prima resta come archivio, e il servizio riparte.
    with zipfile.ZipFile(server.dati / "pack-precedente.zip") as z:
        assert "pack/pack.json" in z.namelist()
    assert server.riavvii == [1]


def test_un_archivio_sbagliato_non_tocca_il_pack(server, tmp_path):
    prima = (server.dati / "pack" / "pack.json").read_text()
    r = server.post("/admin/chatbot/pack", files={"pack": ("x.zip", b"non sono uno zip", "application/zip")})
    assert "Non importato" in r.text and "un archivio .zip" in r.text
    assert (server.dati / "pack" / "pack.json").read_text() == prima
    assert server.riavvii == []


def test_in_sviluppo_non_si_importa(make_client, monkeypatch, tmp_path):
    """Senza cartella dati il pack e' la cartella del suo repository:
    sostituirla toglierebbe anche la storia di git."""
    pack = tmp_path / "repo-del-pack"
    shutil.copytree(PACK, pack)
    (pack / ".git").mkdir()
    monkeypatch.delenv("KNOBOT_DATI", raising=False)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    c = make_client()
    try:
        _entra(c)
        r = c.post("/admin/chatbot/pack",
                   files={"pack": ("nuovo.zip", _nuovo(tmp_path).read_bytes(), "application/zip")})
        assert "Si importa solo sul server" in r.text
        assert (pack / ".git").is_dir()
    finally:
        c.__exit__(None, None, None)
        settings.cache_clear()
