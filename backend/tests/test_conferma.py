"""Il giro di conferma dell'email (Fase 11, gruppo 2)."""
from __future__ import annotations

import asyncio
import json
from email import message_from_bytes, policy
from pathlib import Path

import pytest

from app.agent.loop import Agent, Traccia
from app.azioni import campi as C
from app.azioni.modulo import GettoneNonValido, Moduli, proposta, valida
from app.config import settings
from app.mcpclient.registry import Registro
from tests.conftest import StubAgent, auth, parse_sse
from tests.test_agent_loop import FakeLLM, esegui, recupero, risposta  # noqa: F401
from tests.test_azione_email import VOCE

CAMPI = C.schema(VOCE["campi"])


def _registro(tmp_path: Path) -> Registro:
    file = tmp_path / "mcp_servers.json"
    file.write_text(json.dumps({"servers": [VOCE]}), encoding="utf-8")
    r = Registro(file)
    r.carica()
    asyncio.run(r.leggi_strumenti())
    return r


# ---------- il modulo ----------

def test_la_proposta_tiene_solo_i_campi_del_modello():
    testo = ('Ecco: {"oggetto": "Iscrizione", "messaggio": "Vorrei iscrivermi.", '
             '"email": "finta@x.it", "destinatario": "altro@x.it", "argomento": "inventato"}')
    assert proposta(testo, CAMPI) == {"oggetto": "Iscrizione", "messaggio": "Vorrei iscrivermi."}
    assert proposta("non e' json", CAMPI) == {}


def test_la_validazione_dice_cosa_non_va_campo_per_campo():
    _, errori = valida({"nome": "", "email": "non-email", "oggetto": "x", "messaggio": "y",
                        "argomento": "boh", "telefono": "abc"}, CAMPI)
    assert set(errori) == {"nome", "email", "argomento", "telefono", "consenso"}
    puliti, errori = valida({"nome": "Anna", "email": "anna@esempio.it", "oggetto": "Ciao\nBcc: x@y.z",
                             "messaggio": "Riga uno\nriga due", "argomento": "soci", "consenso": True}, CAMPI)
    assert errori == {}
    assert "\n" not in puliti["oggetto"] and "\n" in puliti["messaggio"]


def test_il_gettone_vale_una_volta_per_quella_sessione():
    m = Moduli(durata_s=60)
    g = m.emetti("s1", "t1", "posta__scrivi", ora=1000)
    assert m.leggi(g, "s1", ora=1001)["a"] == "posta__scrivi"
    with pytest.raises(GettoneNonValido):
        m.leggi(g, "s2", ora=1001)
    with pytest.raises(GettoneNonValido):
        m.leggi(g, "s1", ora=2000)
    with pytest.raises(GettoneNonValido):
        m.leggi(g[:-1] + ("0" if g[-1] != "0" else "1"), "s1", ora=1001)
    m.consuma(g, ora=1002)
    with pytest.raises(GettoneNonValido):
        m.leggi(g, "s1", ora=1003)


# ---------- il turno ----------

def test_un_turno_che_sceglie_l_email_propone_il_modulo_e_non_risponde(tmp_path, recupero):
    llm = FakeLLM([
        risposta("posta__scrivi"),
        risposta('{"oggetto": "Diventare socio", "messaggio": "Vorrei diventare socio."}'),
    ])
    agente = Agent(llm, recupero, mcp=_registro(tmp_path))
    traccia = Traccia()
    eventi = asyncio.run(esegui(agente, "vorrei scrivere all'associazione per diventare socio", traccia=traccia))
    tipi = [e["type"] for e in eventi]
    assert "modulo" in tipi and tipi[-1] == "done"
    modulo = next(e for e in eventi if e["type"] == "modulo")
    assert modulo["valori"] == {"oggetto": "Diventare socio", "messaggio": "Vorrei diventare socio."}
    assert [c["nome"] for c in modulo["campi"]][-1] == "consenso"
    assert "info@esempio.test" not in json.dumps(eventi)   # il destinatario non esce
    assert not any(e.get("tool") == "verifica" for e in eventi)
    assert traccia.azione == "posta__scrivi" and len(llm.conversations) == 2


def test_se_la_proposta_fallisce_il_modulo_arriva_vuoto(tmp_path, recupero):
    from app.llm.client import LLMUnavailable

    class Meta(FakeLLM):
        async def stream(self, messages, tools=None, compito="risposta"):
            if len(self.conversations) == 1:
                self.conversations.append(messages)
                raise LLMUnavailable("giu'")
            async for e in super().stream(messages, tools, compito):
                yield e

    agente = Agent(Meta([risposta("posta__scrivi")]), recupero, mcp=_registro(tmp_path))
    eventi = asyncio.run(esegui(agente, "voglio scrivervi"))
    assert next(e for e in eventi if e["type"] == "modulo")["valori"] == {}


# ---------- la conferma, dal servizio ----------

@pytest.fixture
def servizio(make_client, tmp_path, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "cartella")
    monkeypatch.setenv("SMTP_MITTENTE", "chatbot@esempio.test")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    settings.cache_clear()
    modulo = {"type": "modulo", "azione": "posta__scrivi", "campi": [], "valori": {},
              "informativa": "", "testo": ""}
    client = make_client(StubAgent([modulo, {"type": "token", "text": "Ecco"}, {"type": "done"}]))
    client.app.state.mcp = _registro(tmp_path)
    yield client, tmp_path
    client.__exit__(None, None, None)
    settings.cache_clear()


GIUSTI = {"nome": "Anna Rossi", "email": "anna@esempio.it", "oggetto": "Iscrizione",
          "messaggio": "Vorrei iscrivermi.", "argomento": "soci", "consenso": True}


def _turno(client):
    eventi = parse_sse(client.post("/chat", json={"messages": [{"role": "user", "content": "scrivo"}],
                                                   "session_id": "sess1"}, headers=auth()).text)
    return next(e for e in eventi if e["type"] == "modulo")


def test_la_conferma_controlla_poi_manda_una_volta(servizio):
    client, tmp_path = servizio
    modulo = _turno(client)
    assert modulo["token"]
    corpo = {"token": modulo["token"], "session_id": "sess1"}

    r = client.post("/azione/conferma", json={**corpo, "valori": {**GIUSTI, "email": "rotta"}}, headers=auth())
    assert r.status_code == 422 and "email" in r.json()["errori"]
    posta = tmp_path / "logs" / client.app.state.pack.name / "posta"
    assert not posta.exists()

    r = client.post("/azione/conferma", json={**corpo, "valori": GIUSTI}, headers=auth())
    assert r.status_code == 200 and r.json()["ok"]
    [eml] = list(posta.glob("*.eml"))
    msg = message_from_bytes(eml.read_bytes(), policy=policy.default)
    assert msg["To"] == "info@esempio.test"
    assert "anna@esempio.it" in msg["Reply-To"]
    assert msg["Subject"] == "[chatbot] Iscrizione"
    assert "Vorrei iscrivermi." in msg.get_content()

    # Il limite dell'installazione di prova e' di tre richieste al minuto, e
    # vale anche per le conferme: qui lo si azzera.
    from app.api.security import RateLimiter
    client.app.state.rate_limiter = RateLimiter()
    assert client.post("/azione/conferma", json={**corpo, "valori": GIUSTI}, headers=auth()).status_code == 409
    altra = {"token": modulo["token"], "session_id": "altra", "valori": GIUSTI}
    assert client.post("/azione/conferma", json=altra, headers=auth()).status_code == 409


def test_nel_registro_non_finiscono_i_dati_di_chi_scrive(servizio):
    client, tmp_path = servizio
    modulo = _turno(client)
    client.post("/azione/conferma", json={"token": modulo["token"], "session_id": "sess1",
                                          "valori": GIUSTI}, headers=auth())
    testo = "".join(f.read_text() for f in (tmp_path / "logs").rglob("*.jsonl"))
    righe = [json.loads(r) for r in testo.splitlines()]
    assert any(r["tipo"] == "turno" and r["esito"] == "modulo" for r in righe)
    assert any(r["tipo"] == "azione" and r["esito"] == "inviata" for r in righe)
    assert "anna@esempio.it" not in testo and "Anna Rossi" not in testo and "Vorrei iscrivermi" not in testo


def test_senza_il_token_dell_installazione_non_si_conferma(servizio):
    client, _ = servizio
    r = client.post("/azione/conferma", json={"token": "x" * 20, "session_id": "s", "valori": {}})
    assert r.status_code in (401, 403)
