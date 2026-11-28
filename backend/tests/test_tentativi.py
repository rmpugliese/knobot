"""Il client riprova il modello quando il servizio risponde «troppe
richieste» o «non disponibile», o non si raggiunge: solo prima della prima
parola, e dentro un tetto di attesa."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from app.config import RIPROVA, settings
from app.llm.client import LLMClient, LLMProtocolError, LLMTimeout, LLMUnavailable


def sse(*testi: str) -> bytes:
    corpo = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n" for t in testi)
    return (corpo + "data: [DONE]\n\n").encode()


class Servizio:
    """Risponde a turno con le risposte date; l'ultima vale per sempre."""

    def __init__(self, *risposte):
        self.risposte = list(risposte)
        self.chiamate = 0

    def __call__(self, _request):
        self.chiamate += 1
        r = self.risposte.pop(0) if len(self.risposte) > 1 else self.risposte[0]
        if isinstance(r, Exception):
            raise r
        return r


def client(servizio, tentativi=2, attesa_max_s=10.0):
    dormite: list[float] = []

    async def dormi(secondi):
        dormite.append(secondi)

    c = LLMClient(
        base_url="http://finto/v1", api_key="x", model="finto",
        client=httpx.AsyncClient(transport=httpx.MockTransport(servizio)),
        tentativi=tentativi, attesa_max_s=attesa_max_s, dormi=dormi,
    )
    c.dormite = dormite
    return c


async def eventi(c):
    return [e async for e in c.stream([{"role": "user", "content": "x"}])]


def ok(*testi):
    return httpx.Response(200, content=sse(*testi))


@pytest.mark.parametrize("stato", [429, 500, 502, 503, 504])
async def test_un_errore_che_passa_si_riprova_e_la_risposta_arriva_una_volta(stato):
    s = Servizio(httpx.Response(stato, text="occupato"), ok("Ciao", " mondo"))
    c = client(s)
    tutti = await eventi(c)
    assert s.chiamate == 2
    assert [e["type"] for e in tutti] == ["attesa", "token", "token", "message"]
    assert tutti[0]["motivo"] == str(stato) and tutti[0]["tentativo"] == 1
    assert tutti[-1]["message"]["content"] == "Ciao mondo"
    assert len(c.dormite) == 1 and 0.8 <= c.dormite[0] <= 1.2


async def test_il_servizio_irraggiungibile_si_riprova():
    s = Servizio(httpx.ConnectError("rifiutata"), ok("eccomi"))
    tutti = await eventi(client(s))
    assert tutti[0]["motivo"] == "irraggiungibile" and tutti[-1]["message"]["content"] == "eccomi"


async def test_le_attese_crescono_1_2_4():
    s = Servizio(httpx.Response(503), httpx.Response(503), httpx.Response(503), ok("si"))
    c = client(s, tentativi=4, attesa_max_s=120)
    await eventi(c)
    assert len(c.dormite) == 3
    for secondi, base in zip(c.dormite, (1, 2, 4)):
        assert 0.8 * base <= secondi <= 1.2 * base


async def test_retry_after_in_secondi_si_rispetta():
    s = Servizio(httpx.Response(429, headers={"Retry-After": "3"}), ok("si"))
    c = client(s)
    await eventi(c)
    assert c.dormite == [3.0]


async def test_retry_after_come_data_si_rispetta():
    fra = datetime.now(timezone.utc) + timedelta(seconds=6)
    s = Servizio(httpx.Response(429, headers={"Retry-After": format_datetime(fra, usegmt=True)}), ok("si"))
    c = client(s)
    await eventi(c)
    assert 4.0 <= c.dormite[0] <= 6.0


async def test_un_attesa_oltre_il_tetto_non_si_fa():
    s = Servizio(httpx.Response(429, headers={"Retry-After": "30"}), ok("si"))
    c = client(s)
    with pytest.raises(LLMProtocolError) as errore:
        await eventi(c)
    assert errore.value.status == 429 and c.dormite == [] and s.chiamate == 1


async def test_finiti_i_tentativi_arriva_l_errore():
    s = Servizio(httpx.Response(503))
    c = client(s)
    with pytest.raises(LLMProtocolError):
        await eventi(c)
    assert s.chiamate == 3 and len(c.dormite) == 2


async def test_una_richiesta_sbagliata_non_si_riprova():
    s = Servizio(httpx.Response(400, text="no"), ok("si"))
    with pytest.raises(LLMProtocolError):
        await eventi(client(s))
    assert s.chiamate == 1


async def test_il_tempo_scaduto_non_si_riprova():
    s = Servizio(httpx.ReadTimeout("lento"), ok("si"))
    with pytest.raises(LLMTimeout):
        await eventi(client(s))
    assert s.chiamate == 1


async def test_un_errore_dentro_lo_stream_non_si_riprova():
    errore = b'data: {"error": {"message": "qualcosa"}}\n\n'
    s = Servizio(httpx.Response(200, content=errore), ok("si"))
    with pytest.raises(LLMProtocolError):
        await eventi(client(s))
    assert s.chiamate == 1


async def test_dopo_la_prima_parola_non_si_riprova():
    class Interrotto(httpx.SyncByteStream, httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sse("Comincio")[:-len(b"data: [DONE]\n\n")]
            raise httpx.ReadError("caduta")

    s = Servizio(httpx.Response(200, stream=Interrotto()), ok("di nuovo"))
    with pytest.raises(LLMUnavailable):
        await eventi(client(s))
    assert s.chiamate == 1


async def test_senza_tentativi_il_client_fa_come_prima():
    s = Servizio(httpx.Response(503), ok("si"))
    with pytest.raises(LLMProtocolError):
        await eventi(client(s, tentativi=0, attesa_max_s=0))
    assert s.chiamate == 1


def test_i_tetti_del_chatbot_e_dei_lavori():
    assert RIPROVA["chatbot"] == {"tentativi": 2, "attesa_max_s": 10.0}
    assert RIPROVA["lavori"] == {"tentativi": 4, "attesa_max_s": 120.0}


def test_la_prova_del_collegamento_non_riprova(monkeypatch):
    from app.admin import modello
    from app.llm import client as modulo

    creati = []
    vero = modulo.LLMClient

    def spia(**campi):
        c = vero(**campi)
        creati.append(c)
        return c

    monkeypatch.setattr(modulo, "LLMClient", spia)
    modulo.dal_profilo(modello.settings(), max_tokens=10)
    assert creati[0].tentativi == 0


def test_il_servizio_usa_i_numeri_del_chatbot(client):
    llm = client.app.state.llm
    assert (llm.tentativi, llm.attesa_max_s) == (2, 10.0)


# ---------- il motore: l'attesa arriva al widget e nella traccia ----------

from app.agent.loop import Agent, Traccia  # noqa: E402
from tests.test_agent_loop import (  # noqa: E402,F401 - recupero e' una fixture
    NESSUNO, FakeLLM, FintoRegistro, esegui, recupero, risposta,
)

ATTESA = {"type": "attesa", "secondi": 1.0, "tentativo": 1, "motivo": "503"}


async def test_un_turno_con_il_servizio_occupato_manda_l_attesa_e_poi_risponde(recupero):
    traccia = Traccia()
    llm = FakeLLM([[ATTESA, *risposta("Su questo non abbiamo nulla.")]])
    eventi = await esegui(Agent(llm, recupero), "che cos'è la propoli?", traccia=traccia)
    tipi = [e["type"] for e in eventi]
    assert {"type": "attesa", "secondi": 1.0} in eventi
    assert tipi.index("attesa") < tipi.index("token") and tipi[-1] == "done"
    assert traccia.attese == [{"motivo": "503", "secondi": 1.0}]


async def test_anche_la_scelta_dello_strumento_passa_l_attesa(recupero):
    traccia = Traccia()
    llm = FakeLLM([[ATTESA, *NESSUNO], risposta("Su questo non abbiamo nulla.")])
    eventi = await esegui(Agent(llm, recupero, mcp=FintoRegistro()), "che cos'è la propoli?",
                          traccia=traccia)
    tipi = [e["type"] for e in eventi]
    scelta = next(i for i, e in enumerate(eventi) if e.get("tool") == "scelta")
    assert tipi[scelta + 1] == "attesa"
    assert traccia.scelta == "nessuno" and len(traccia.attese) == 1


async def test_anche_la_traduzione_passa_l_attesa(recupero):
    wiki = recupero.wiki
    if not wiki.lingue or wiki.lingue.riconosci("what is propolis and how is it made?") == wiki.lingue.predefinita:
        pytest.skip("il pack di prova non traduce")
    traccia = Traccia()
    llm = FakeLLM([[ATTESA, *risposta("che cos'è la propoli e come si fa?")],
                   risposta("Su questo non abbiamo nulla.")])
    eventi = await esegui(Agent(llm, recupero), "what is propolis and how is it made?", traccia=traccia)
    tipi = [e["type"] for e in eventi]
    lingua = next(i for i, e in enumerate(eventi) if e.get("tool") == "lingua")
    assert tipi[lingua + 1] == "attesa"
    assert traccia.tradotta == "che cos'è la propoli e come si fa?"


# ---------- il registro e la Home ----------

def test_il_registro_scrive_le_attese(tmp_path):
    from app.registro.scrittore import Registro

    registro = Registro(tmp_path, "pack-prova")
    traccia = Traccia()
    traccia.attese.append({"motivo": "429", "secondi": 2.0})
    registro.turno(sessione="s", turno="t", installazione="i", modello="m",
                   domanda="d", risposta="r", esito="risposta", traccia=traccia)
    (riga,) = [r for r in registro.righe() if r.get("tipo") == "turno"]
    assert riga["attese"] == [{"motivo": "429", "secondi": 2.0}]


def test_la_home_conta_i_turni_riprovati(make_client, monkeypatch, tmp_path):
    from app.admin.sicurezza import hash_password
    from app.registro.scrittore import Registro

    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password("una-password-di-prova"))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    c = make_client()
    try:
        c.post("/admin/accesso", content="utente=roberto&password=una-password-di-prova",
               headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        c.app.state.registro = registro = Registro(tmp_path, "pack-prova")
        assert "con il modello occupato" not in c.get("/admin").text   # zero: non si mostra
        for attese in ([{"motivo": "503", "secondi": 1.0}], []):
            t = Traccia()
            t.attese.extend(attese)
            registro.turno(sessione="s", turno="t", installazione="i", modello="m",
                           domanda="d", risposta="r", esito="risposta", traccia=t)
        home = c.get("/admin").text
        assert "<span>1</span>con il modello occupato, riprovate" in home
    finally:
        c.__exit__(None, None, None)
        settings.cache_clear()


# ---------- da capo a fondo: /chat con un servizio che e' occupato al primo colpo ----------

def test_chat_con_il_servizio_occupato_al_primo_colpo(make_client, recupero, tmp_path):  # noqa: F811
    from app.registro.scrittore import Registro
    from tests.conftest import auth, parse_sse

    s = Servizio(httpx.Response(503, text="All backends failed"), ok("Su questo non abbiamo nulla."))
    llm = client(s, **RIPROVA["chatbot"])
    c = make_client(Agent(llm, recupero))
    try:
        c.app.state.registro = registro = Registro(tmp_path, "pack-prova")
        corpo = {"messages": [{"role": "user", "content": "che cos'è la propoli?"}]}
        eventi = parse_sse(c.post("/chat", json=corpo, headers=auth()).text)
        tipi = [e["type"] for e in eventi]
        assert tipi[0] == "meta" and tipi[-1] == "done"
        assert tipi.index("attesa") < tipi.index("token")
        assert "503" not in json.dumps([e for e in eventi if e["type"] == "attesa"])
        assert s.chiamate == 2 and len(llm.dormite) == 1
        (riga,) = [r for r in registro.righe() if r.get("tipo") == "turno"]
        assert riga["esito"] == "risposta" and riga["attese"][0]["motivo"] == "503"
    finally:
        c.__exit__(None, None, None)
