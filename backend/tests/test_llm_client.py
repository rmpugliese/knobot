"""Il client LLM, contro un finto endpoint OpenAI-compatible.

La ricomposizione dei tool call dai delta e' la parte che si rompe piu'
spesso: nome e argomenti arrivano a pezzi e l'indice e' l'unica cosa che li
tiene insieme. Qui si prova con i pezzi spezzati nei punti peggiori.
"""
from __future__ import annotations

import json

import httpx
import pytest

from app.llm.client import (
    LLMClient,
    LLMProtocolError,
    LLMTimeout,
    LLMUnavailable,
)


def sse(*chunks: dict) -> bytes:
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    return (body + "data: [DONE]\n\n").encode()


def delta(**fields) -> dict:
    return {"choices": [{"delta": fields}]}


def client_for(handler) -> LLMClient:
    transport = httpx.MockTransport(handler)
    return LLMClient(
        base_url="http://finto/v1",
        api_key="x",
        model="finto",
        client=httpx.AsyncClient(transport=transport),
    )


async def collect(client: LLMClient, **kwargs):
    tokens: list[str] = []
    message: dict | None = None
    async for event in client.stream([{"role": "user", "content": "x"}], **kwargs):
        if event["type"] == "token":
            tokens.append(event["text"])
        else:
            message = event["message"]
    return tokens, message


async def test_testo_in_streaming():
    def handler(_request):
        return httpx.Response(200, content=sse(delta(content="Ciao"), delta(content=" mondo")))

    tokens, message = await collect(client_for(handler))
    assert tokens == ["Ciao", " mondo"]
    assert message == {"role": "assistant", "content": "Ciao mondo"}


async def test_tool_call_spezzato_su_piu_delta():
    """Nome e argomenti arrivano a pezzi: vanno ricomposti in una sola chiamata."""

    def handler(_request):
        return httpx.Response(
            200,
            content=sse(
                delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "ora_"}}]),
                delta(tool_calls=[{"index": 0, "function": {"name": "corrente"}}]),
                delta(tool_calls=[{"index": 0, "function": {"arguments": '{"fu'}}]),
                delta(tool_calls=[{"index": 0, "function": {"arguments": 'so":"UTC"}'}}]),
            ),
        )

    _, message = await collect(client_for(handler))
    assert message is not None
    calls = message["tool_calls"]
    assert len(calls) == 1
    assert calls[0]["id"] == "c1"
    assert calls[0]["function"]["name"] == "ora_corrente"
    assert json.loads(calls[0]["function"]["arguments"]) == {"fuso": "UTC"}


async def test_due_tool_call_nello_stesso_turno():
    """L'indice e' l'unica cosa che tiene separate due chiamate intrecciate."""

    def handler(_request):
        return httpx.Response(
            200,
            content=sse(
                delta(tool_calls=[{"index": 0, "id": "a", "function": {"name": "uno"}}]),
                delta(tool_calls=[{"index": 1, "id": "b", "function": {"name": "due"}}]),
                delta(tool_calls=[{"index": 0, "function": {"arguments": "{}"}}]),
                delta(tool_calls=[{"index": 1, "function": {"arguments": "{}"}}]),
            ),
        )

    _, message = await collect(client_for(handler))
    assert message is not None
    assert [c["function"]["name"] for c in message["tool_calls"]] == ["uno", "due"]


async def test_id_mancante_viene_generato():
    """Alcuni server omettono l'id: il ciclo agentico ne ha bisogno per
    associare il risultato alla chiamata."""

    def handler(_request):
        return httpx.Response(
            200,
            content=sse(delta(tool_calls=[{"index": 0, "function": {"name": "x", "arguments": "{}"}}])),
        )

    _, message = await collect(client_for(handler))
    assert message is not None
    assert message["tool_calls"][0]["id"]


async def test_delta_vuoti_e_righe_non_valide_vengono_ignorati():
    def handler(_request):
        body = (
            "data: {}\n\n"
            "data: \n\n"
            ": commento\n\n"
            "data: non-json\n\n"
            'data: {"choices":[]}\n\n'
            + f"data: {json.dumps(delta(content='ok'))}\n\n"
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body.encode())

    tokens, message = await collect(client_for(handler))
    assert tokens == ["ok"]
    assert message is not None
    assert message["content"] == "ok"


async def test_risposta_di_errore_del_servizio():
    def handler(_request):
        return httpx.Response(500, text="modello non caricato")

    with pytest.raises(LLMProtocolError) as info:
        await collect(client_for(handler))
    assert info.value.code == "llm_protocol"
    assert "500" in str(info.value)


async def test_servizio_irraggiungibile():
    def handler(_request):
        raise httpx.ConnectError("connessione rifiutata")

    with pytest.raises(LLMUnavailable) as info:
        await collect(client_for(handler))
    assert info.value.code == "llm_unavailable"


async def test_timeout():
    def handler(_request):
        raise httpx.ReadTimeout("scaduto")

    with pytest.raises(LLMTimeout) as info:
        await collect(client_for(handler))
    assert info.value.code == "llm_timeout"


async def test_gli_strumenti_finiscono_nella_richiesta():
    inviato: dict = {}

    def handler(request: httpx.Request):
        inviato.update(json.loads(request.content))
        return httpx.Response(200, content=sse(delta(content="ok")))

    schema = [{"type": "function", "function": {"name": "x", "parameters": {}}}]
    await collect(client_for(handler), tools=schema)
    assert inviato["tools"] == schema
    assert inviato["tool_choice"] == "auto"
    assert inviato["stream"] is True


async def test_il_pensiero_non_e_la_risposta():
    """I modelli di ragionamento mandano il pensiero su `reasoning_content`:
    non va mostrato all'utente e non va confuso con la risposta."""

    def handler(_request):
        return httpx.Response(
            200,
            content=sse(
                delta(reasoning_content="Sto valutando le opzioni..."),
                delta(reasoning_content=" ancora un momento..."),
                delta(content="Ecco la risposta."),
            ),
        )

    tokens, message = await collect(client_for(handler))
    assert tokens == ["Ecco la risposta."]
    assert message is not None
    assert message["content"] == "Ecco la risposta."
    assert "valutando" not in message["content"]


async def test_solo_pensiero_e_un_errore_spiegato():
    """Con un tetto di token basso un modello di ragionamento consuma tutto a
    pensare. Senza questo controllo l'utente vedrebbe una risposta vuota."""
    from app.llm.client import LLMEmptyAnswer

    def handler(_request):
        return httpx.Response(200, content=sse(delta(reasoning_content="penso...")))

    with pytest.raises(LLMEmptyAnswer) as info:
        await collect(client_for(handler))
    assert info.value.code == "llm_empty_answer"
    assert "LLM_MAX_TOKENS" in str(info.value)


async def test_max_tokens_viene_inviato():
    inviato: dict = {}

    def handler(request: httpx.Request):
        inviato.update(json.loads(request.content))
        return httpx.Response(200, content=sse(delta(content="ok")))

    await collect(client_for(handler))
    assert inviato["max_tokens"] > 0


async def test_errore_dentro_lo_stream_non_viene_ingoiato():
    """Alcuni servizi riportano l'errore nel corpo dello stream con stato 200.
    Ignorandolo la risposta risulta vuota, e il guasto resta invisibile: e'
    cosi' che 44 distillazioni sono fallite senza che nessuno se ne accorgesse."""

    def handler(_request):
        body = (
            'event: error\n'
            'data: {"error":{"message":"prompt piu lungo del contesto"}}\n\n'
        )
        return httpx.Response(200, content=body.encode())

    with pytest.raises(LLMProtocolError) as info:
        await collect(client_for(handler))
    assert "contesto" in str(info.value)
