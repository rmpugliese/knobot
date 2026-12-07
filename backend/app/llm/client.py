"""Client per endpoint OpenAI-compatible, in streaming.

Un solo protocollo copre LM Studio, Ollama, vLLM e i provider remoti: cambia
`LLM_BASE_URL`, non il codice. E' il vincolo su cui poggia tutta la strategia
sul modello locale, quindi qui non entra nessun SDK di nessun fornitore.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

log = logging.getLogger("knobot")


class LLMError(RuntimeError):
    """Errore risalente al modello o al suo endpoint.

    `code` finisce nell'evento di errore del contratto SSE, `message` e'
    pensato per essere letto da una persona.
    """

    code = "llm_error"
    # Passeggero: il servizio non c'era o non ha risposto in tempo, e
    # riprovare piu' tardi puo' riuscire. Non dice niente della richiesta.
    passeggero = False


class LLMUnavailable(LLMError):
    code = "llm_unavailable"
    passeggero = True


class LLMTimeout(LLMError):
    code = "llm_timeout"
    passeggero = True


class LLMProtocolError(LLMError):
    code = "llm_protocol"

    def __init__(self, message: str, status: int | None = None,
                 riprova_fra: float | None = None) -> None:
        super().__init__(message)
        self.status = status
        # I secondi che il servizio chiede di aspettare (`Retry-After`), se
        # li dice.
        self.riprova_fra = riprova_fra

    @property
    def passeggero(self) -> bool:  # type: ignore[override]
        # Un 5xx e' il servizio, un 429 e' la quota: tornano. Un 4xx e' la
        # richiesta, e rifatta uguale sbaglia uguale.
        return self.status is not None and (self.status >= 500 or self.status == 429)


class LLMEmptyAnswer(LLMError):
    """Il modello ha ragionato senza produrre una risposta visibile."""

    code = "llm_empty_answer"


class LLMClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 8000,
        timeout_s: float = 120.0,
        client: httpx.AsyncClient | None = None,
        parametri: dict[str, Any] | None = None,
        ragiona: dict[str, bool] | None = None,
        senza_ragionamento: dict[str, Any] | None = None,
        tentativi: int = 0,
        attesa_max_s: float = 0.0,
        dormi: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # Quante volte si riprova una chiamata caduta per un errore che passa
        # da solo, e quanti secondi si aspettano in tutto. Zero: come prima.
        self.tentativi = max(0, int(tentativi))
        self.attesa_max_s = max(0.0, float(attesa_max_s))
        self._dormi = dormi or asyncio.sleep
        # Cio' che un servizio vuole in piu' nel corpo della richiesta, dal
        # profilo: per esempio spegnere il ragionamento nascosto, che ogni
        # servizio chiede con una chiave sua.
        self.parametri = dict(parametri or {})
        # Per compito («scelta», «risposta», «wiki»): se il modello ragiona.
        # Un compito che non c'e' ragiona, come fa il servizio.
        self.ragiona = dict(ragiona or {})
        self.senza_ragionamento = dict(senza_ragionamento or {})
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s, connect=10.0),
            headers={"Authorization": f"Bearer {api_key or 'none'}"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        compito: str = "risposta",
    ) -> AsyncIterator[dict[str, Any]]:
        """Emette `{"type": "token"}` mentre il modello scrive e, alla fine,
        `{"type": "message"}` con il messaggio completo dell'assistente.

        Se il servizio risponde «troppe richieste» o «non disponibile», o non
        si raggiunge, prima che il modello abbia scritto qualcosa, si
        riprova: fino a `tentativi` volte, entro `attesa_max_s` secondi di
        attesa in tutto. Prima di ogni attesa emette `{"type": "attesa"}`,
        perche' chi aspetta sappia perche'. Una risposta gia' cominciata non
        si rifa': si ripeterebbe davanti a chi legge.
        """
        tentativo = 0
        aspettato = 0.0
        while True:
            scritto = False
            try:
                async for evento in self._una_volta(messages, tools, compito):
                    scritto = True
                    yield evento
                return
            except LLMError as exc:
                if scritto or tentativo >= self.tentativi or not da_riprovare(exc):
                    raise
                secondi = _attesa(exc, tentativo)
                if aspettato + secondi > self.attesa_max_s:
                    # Aspettare per poi rinunciare non serve a nessuno.
                    raise
                tentativo += 1
                aspettato += secondi
                motivo = _motivo(exc)
                log.warning("il modello: %s, riprovo fra %.1f s (tentativo %d di %d)",
                            motivo, secondi, tentativo, self.tentativi)
                yield {"type": "attesa", "secondi": round(secondi, 1),
                       "tentativo": tentativo, "motivo": motivo}
                await self._dormi(secondi)

    async def _una_volta(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
        compito: str,
    ) -> AsyncIterator[dict[str, Any]]:
        """Una chiamata, senza riprovare.

        I tool call arrivano spezzati sui delta e vanno ricomposti per indice:
        e' il punto piu' delicato di tutto il ciclo agentico.
        """
        payload: dict[str, Any] = {
            **self.parametri,
            **({} if self.ragiona.get(compito, True) else self.senza_ragionamento),
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
        }
        if self.model:
            payload["model"] = self.model
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        content = ""
        reasoning = 0
        calls: dict[int, dict[str, Any]] = {}

        try:
            async with self._client.stream(
                "POST", f"{self.base_url}/chat/completions", json=payload
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode(errors="replace")[:400]
                    raise LLMProtocolError(
                        f"Il modello ha risposto {response.status_code}: {body}",
                        status=response.status_code,
                        riprova_fra=_retry_after(response.headers.get("retry-after")),
                    )

                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        # Frammento non interpretabile: saltarlo e' preferibile
                        # a interrompere una risposta altrimenti valida.
                        continue

                    # Alcuni servizi riportano l'errore DENTRO lo stream, con
                    # stato 200. Ignorandolo la risposta risulta semplicemente
                    # vuota: e' cosi' che 44 distillazioni sono fallite senza
                    # che nessuno se ne accorgesse.
                    if isinstance(chunk, dict) and chunk.get("error"):
                        errore = chunk["error"]
                        messaggio = (
                            errore.get("message") if isinstance(errore, dict) else str(errore)
                        )
                        raise LLMProtocolError(f"Il servizio ha risposto: {messaggio}")

                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}

                    text = delta.get("content")
                    if text:
                        content += text
                        yield {"type": "token", "text": text}

                    # I modelli di ragionamento mandano il pensiero su un campo
                    # separato. Non e' la risposta e non va mostrato, ma va
                    # contato: se resta l'unica cosa prodotta, il silenzio ha
                    # una spiegazione precisa da dare invece di una risposta
                    # vuota.
                    if delta.get("reasoning_content"):
                        reasoning += len(delta["reasoning_content"])

                    for raw_call in delta.get("tool_calls") or []:
                        _accumulate_call(calls, raw_call)

        except httpx.TimeoutException as exc:
            raise LLMTimeout(f"Il modello non ha risposto entro il tempo massimo: {exc}") from exc
        except httpx.ConnectError as exc:
            raise LLMUnavailable(
                f"Nessuna risposta da {self.base_url}. Il servizio del modello e' avviato?"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"Comunicazione con {self.base_url} fallita: {exc}") from exc

        if not content and not calls and reasoning:
            raise LLMEmptyAnswer(
                f"Il modello ha esaurito i {self.max_tokens} token ragionando, "
                "senza arrivare a una risposta. Alza il limite di token del "
                "profilo (cruscotto, pagina Modello), o LLM_MAX_TOKENS nel .env."
            )

        message: dict[str, Any] = {"role": "assistant", "content": content}
        if calls:
            ordered = [calls[index] for index in sorted(calls)]
            for position, call in enumerate(ordered):
                if not call["id"]:
                    # Alcuni server omettono l'id: il ciclo agentico ne ha
                    # bisogno per associare il risultato alla chiamata.
                    call["id"] = f"call_{position}_{call['function']['name']}"
            message["tool_calls"] = ordered
        yield {"type": "message", "message": message}


def da_riprovare(exc: LLMError) -> bool:
    """Un errore che puo' passare da solo, e che riprovare non peggiora.

    Il servizio irraggiungibile, un 429 o un 5xx. Non il tempo scaduto: un
    altro tentativo raddoppierebbe un'attesa gia' lunga. Non un errore
    scritto dentro lo stream: non dice se passa.
    """
    if isinstance(exc, LLMUnavailable):
        return True
    return isinstance(exc, LLMProtocolError) and exc.status is not None and exc.passeggero


def _motivo(exc: LLMError) -> str:
    status = getattr(exc, "status", None)
    return str(status) if status else "irraggiungibile"


def _attesa(exc: LLMError, tentativo: int) -> float:
    """Quanto aspettare: quello che chiede il servizio, se lo chiede;
    altrimenti 1, 2, 4 secondi, con un poco di variazione, perche' chi
    riprova insieme non si ritrovi insieme."""
    chiesto = getattr(exc, "riprova_fra", None)
    if chiesto is not None:
        return chiesto
    return (2 ** tentativo) * random.uniform(0.8, 1.2)


def _retry_after(valore: str | None) -> float | None:
    """`Retry-After` in secondi, o come data HTTP. Illeggibile: nessuno."""
    if not valore:
        return None
    valore = valore.strip()
    try:
        return max(0.0, float(valore))
    except ValueError:
        pass
    try:
        quando = parsedate_to_datetime(valore)
    except (TypeError, ValueError):
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    return max(0.0, (quando - datetime.now(timezone.utc)).total_seconds())


def _accumulate_call(calls: dict[int, dict[str, Any]], raw: dict[str, Any]) -> None:
    """Ricompone un tool call spezzato su piu' delta.

    Nome e argomenti arrivano a pezzi, e l'indice e' l'unica cosa che li tiene
    insieme quando il modello ne chiede piu' d'uno nello stesso turno.
    """
    index = raw.get("index", 0)
    slot = calls.setdefault(
        index,
        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
    )
    if raw.get("id"):
        slot["id"] = raw["id"]
    function = raw.get("function") or {}
    if function.get("name"):
        slot["function"]["name"] += function["name"]
    if function.get("arguments"):
        slot["function"]["arguments"] += function["arguments"]


async def contesto_caricato(base_url: str, modello: str) -> int | None:
    """Quanti token di contesto ha davvero il modello caricato.

    Non e' una curiosita': LM Studio carica un modello con un contesto proprio,
    spesso molto piu' piccolo di quello che il modello sopporta —
    `gpt-oss-20b` regge 131.072 token ed e' stato caricato con 8.192. Quando
    il prompt sfora, non arriva un errore che lo dica: arriva una risposta
    malformata, e il difetto si presenta come «il modello ogni tanto sbaglia».

    E' gia' successo due volte in questo progetto. La prima ha fatto fallire in
    silenzio 44 sorgenti su 215 nella distillazione.

    Restituisce None se il servizio non espone l'informazione: non tutti i
    server OpenAI-compatible lo fanno, e mancare il dato non e' un errore.
    """
    import httpx

    url = base_url.rstrip("/").removesuffix("/v1") + "/api/v0/models"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            risposta = await client.get(url)
            risposta.raise_for_status()
            for voce in risposta.json().get("data", []):
                if voce.get("id") == modello:
                    valore = voce.get("loaded_context_length")
                    return int(valore) if valore else None
    except Exception:  # noqa: BLE001 - l'assenza del dato non deve fermare nulla
        return None
    return None


def dal_profilo(config: Any, **sopra: Any) -> LLMClient:
    """Il client con tutto cio' che dice il profilo attivo; `sopra` cambia
    un campo per una volta (il modello del banco, i token della wiki)."""
    from ..config import COMPITI

    campi = {
        "base_url": config.llm_base_url,
        "api_key": config.llm_api_key,
        "model": config.llm_model,
        "temperature": config.llm_temperature,
        "max_tokens": config.llm_max_tokens,
        "timeout_s": config.llm_timeout_s,
        "parametri": config.llm_parametri,
        "ragiona": {c: getattr(config, campo) for c, campo in COMPITI.items()},
        "senza_ragionamento": config.llm_senza_ragionamento,
    }
    campi.update({k: v for k, v in sopra.items() if v is not None})
    return LLMClient(**campi)
