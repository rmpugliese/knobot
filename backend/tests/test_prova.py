"""La domanda di prova del cruscotto: il turno guardato da dentro."""
from __future__ import annotations

import pytest

from app.admin import prova
from app.admin.sicurezza import hash_password
from app.agent.loop import Agent, Traccia
from app.config import settings
from tests.conftest import parse_sse
from tests.test_agent_loop import FakeLLM, esegui, recupero, risposta  # noqa: F401
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra

INVENTATA = "Vedi ([Inventata](https://sito.test/inventata/), 2020)."
NIENTE = "Su questo non abbiamo nulla."


async def test_senza_dettagli_la_traccia_non_tiene_i_testi(recupero):
    traccia = Traccia()
    await esegui(Agent(FakeLLM([risposta(NIENTE)]), recupero), "che cos'è la propoli?", traccia=traccia)
    assert traccia.prompt == [] and traccia.stesure == []


async def test_con_i_dettagli_tiene_prompt_e_stesure(recupero):
    traccia = Traccia(dettagli=True)
    llm = FakeLLM([risposta(INVENTATA), risposta(NIENTE)])
    await esegui(Agent(llm, recupero), "che cos'è la propoli?", traccia=traccia)
    assert traccia.prompt[0]["role"] == "system"
    assert "che cos'è la propoli?" in traccia.prompt[-1]["content"]
    # Il prompt della prima stesura, non quello allungato dalla correzione.
    assert len(traccia.prompt) == len(llm.conversations[0])
    assert traccia.stesure == [INVENTATA, NIENTE]


async def test_ogni_passo_ha_il_suo_dettaglio(recupero):
    llm = FakeLLM([risposta(INVENTATA), risposta(NIENTE)])
    eventi = [e async for e in prova.prova(Agent(llm, recupero), "che cos'è la propoli?")]
    dettagli = {}
    for e in eventi:
        if e["type"] == "dettaglio":
            dettagli.setdefault(e["tool"], []).append({v["titolo"]: v["testo"] for v in e["voci"]})
    assert "Il prompt composto" in dettagli["risposta"][0]
    prima, seconda = dettagli["verifica"]
    assert prima["La stesura controllata"] == INVENTATA and prima["Scartata"]
    assert seconda["La stesura controllata"] == NIENTE and "Esito" in seconda
    assert dettagli["rimedio"][0]["Cosa si è chiesto di correggere"] == prima["Scartata"]
    # Il dettaglio arriva subito dopo la fine del suo passo.
    i = next(i for i, e in enumerate(eventi) if e["type"] == "tool_end" and e["tool"] == "wiki")
    assert eventi[i + 1]["type"] == "dettaglio" and eventi[i + 1]["tool"] == "wiki"
    assert eventi[-1]["type"] == "traccia" and eventi[-1]["rimedi"] == 1


@pytest.fixture
def collegato(make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_la_prova_vuole_l_accesso(make_client):
    client = make_client()
    r = client.post("/admin/prova", json={"domanda": "ciao"}, follow_redirects=False)
    assert r.status_code == 303
    client.__exit__(None, None, None)


def test_la_prova_non_scrive_nel_registro(collegato):
    registro = collegato.app.state.registro
    prima = len(registro.righe(giorni=0))
    r = collegato.post("/admin/prova", json={"domanda": "ciao"})
    assert r.status_code == 200
    tipi = [e["type"] for e in parse_sse(r.text)]
    assert tipi[-1] == "traccia" and "token" in tipi
    assert len(registro.righe(giorni=0)) == prima
    assert "Domanda di prova" in collegato.get("/admin/prova").text


def test_una_domanda_vuota_non_parte(collegato):
    assert collegato.post("/admin/prova", json={"domanda": "  "}).status_code == 422
