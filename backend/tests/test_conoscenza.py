"""La base di conoscenza dal cruscotto: i lavori, uno alla volta."""
from __future__ import annotations

import asyncio
import sys

import pytest

from app.admin import conoscenza as C
from app.config import settings
from tests.conftest import parse_sse
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra, hash_password

VELOCE = C.Lavoro("veloce", "Veloce", "", ("-c", "print('uno'); print('due')"), cambia_la_wiki=True)
LENTO = C.Lavoro("lento", "Lento", "", ("-c", "import time; print('parto', flush=True); time.sleep(30)"))
SBAGLIA = C.Lavoro("sbaglia", "Sbaglia", "", ("-c", "import sys; print('no'); sys.exit(2)"))


@pytest.fixture
def finti(monkeypatch):
    monkeypatch.setattr(C, "LAVORI", {l.id: l for l in (VELOCE, LENTO, SBAGLIA)})


def _esegui(lavori: C.Lavori, id: str):
    async def giro():
        await lavori.lancia(id, dict(__import__("os").environ))
        return [e async for e in lavori.segui()]
    return asyncio.run(giro())


def test_un_lavoro_manda_le_righe_e_finisce(tmp_path, finti):
    fatti = []
    lavori = C.Lavori(tmp_path, dopo=fatti.append)
    eventi = _esegui(lavori, "veloce")
    assert [e["testo"] for e in eventi if e["type"] == "riga"] == ["uno", "due"]
    assert eventi[-1]["type"] == "fine" and eventi[-1]["esito"] == "riuscito"
    assert fatti == [VELOCE]                       # la wiki si rilegge
    testa, uscita = lavori.ultimo("veloce")
    assert "riuscito" in testa and uscita.splitlines() == ["uno", "due"]


def test_un_lavoro_che_sbaglia_non_rilegge_la_wiki(tmp_path, finti):
    fatti = []
    lavori = C.Lavori(tmp_path, dopo=fatti.append)
    eventi = _esegui(lavori, "sbaglia")
    assert eventi[-1]["esito"] == "finito con errori" and eventi[-1]["codice"] == 2
    assert fatti == []


def test_uno_alla_volta_e_si_ferma(tmp_path, finti):
    async def giro():
        lavori = C.Lavori(tmp_path)
        await lavori.lancia("lento", dict(__import__("os").environ))
        with pytest.raises(C.Occupato):
            await lavori.lancia("veloce", {})
        eventi = []
        async for e in lavori.segui():
            eventi.append(e)
            if e.get("testo") == "parto":
                assert lavori.ferma()
        return lavori, eventi
    lavori, eventi = asyncio.run(giro())
    assert eventi[-1]["esito"] == "fermato"
    assert not lavori.occupato and not lavori.ferma()


def test_l_ambiente_porta_pack_e_profilo(tmp_path):
    env = C.ambiente(tmp_path, "un-profilo")
    assert env["PACK_DIR"] == str(tmp_path) and env["MODELLO"] == "un-profilo"
    assert env["PYTHONUNBUFFERED"] == "1"


def test_i_lavori_veri_sono_comandi_che_esistono():
    for l in (*C.LAVORI.values(), *C.DA_ZERO_NUOVI.values()):
        assert l.argomenti[:2] in (
            ("-m", "backend.app.sources"), ("-m", "backend.app.wiki"), ("-m", "backend.app.agent"),
        )


@pytest.fixture
def cruscotto(make_client, monkeypatch, finti):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_la_pagina_e_un_lavoro_dal_cruscotto(cruscotto):
    pagina = cruscotto.get("/admin/conoscenza")
    assert pagina.status_code == 200 and "sorgenti" in pagina.text and "Veloce" in pagina.text
    assert cruscotto.post("/admin/conoscenza/lavoro/veloce").status_code == 200
    eventi = parse_sse(cruscotto.get("/admin/conoscenza/flusso").text)
    assert [e["testo"] for e in eventi if e["type"] == "riga"] == ["uno", "due"]
    assert eventi[-1]["esito"] == "riuscito"
    assert "L'ultima volta" in cruscotto.get("/admin/conoscenza").text
    assert cruscotto.post("/admin/conoscenza/lavoro/inventato").status_code == 404


@pytest.mark.parametrize("metodo, url", [
    ("get", "/admin/conoscenza"), ("post", "/admin/conoscenza/lavoro/veloce"),
    ("get", "/admin/conoscenza/flusso"), ("post", "/admin/conoscenza/ferma"),
])
def test_senza_sessione_non_parte_niente(make_client, metodo, url, finti):
    client = make_client()
    r = getattr(client, metodo)(url, follow_redirects=False)
    assert r.status_code == 303
    client.__exit__(None, None, None)
