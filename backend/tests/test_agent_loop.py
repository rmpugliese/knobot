"""Un turno: si recupera, si risponde, si verifica."""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from app.agent.loop import Agent, Traccia
from app.agent.prompts import NON_VERIFICABILE
from app.agent.recupero import Recupero, gia_verificati, query
from app.llm.client import LLMUnavailable
from app.sources.config import SourcesConfig
from app.sources.store import SourceStore
from app.wiki.config import WikiConfig
from app.wiki.indice import costruisci
from tests.pacco import PACK



@pytest.fixture(scope="module")
def recupero() -> Recupero:
    """Il recupero vero sulla wiki vera: e' quello che gira in produzione, e
    costruirne uno finto nasconderebbe proprio i difetti che contano."""
    wiki = WikiConfig.load(PACK / "pack.json")
    sorgenti = SourcesConfig.load(PACK / "sources.json")
    return Recupero(
        costruisci(wiki), wiki, SourceStore(sorgenti.output_dir), sorgenti.site
    )


class FakeLLM:
    """Riproduce una sequenza di turni del modello, uno per chiamata."""

    def __init__(self, rounds: list[list[dict[str, Any]]], raises: Exception | None = None) -> None:
        self.rounds = rounds
        self.raises = raises
        self.conversations: list[list[dict[str, Any]]] = []
        self.offerti: list[int] = []
        self.compiti: list[str] = []

    async def stream(self, messages, tools=None, compito="risposta") -> AsyncIterator[dict[str, Any]]:
        self.conversations.append([dict(m) for m in messages])
        self.compiti.append(compito)
        self.offerti.append(len(tools or []))
        if self.raises:
            raise self.raises
        for event in self.rounds.pop(0):
            yield event


# Cio' che la scheda dello strumento finto dichiara: il motore lo compone
# senza sapere cosa dice.
QUANDO = ("**quali studi sono aperti adesso** nel registro di prova;",)
DOPO = "ISTRUZIONE DELLA SCHEDA: riporta gli studi come sono."
CHI = "il registro di prova"


class FintoRegistro:
    """Un registro che non apre connessioni.

    La sessione MCP e' finta come lo e' il modello: un test che dipende da un
    servizio esterno fallisce per ragioni che non riguardano il codice.
    """

    def __init__(self, esito=None, guasto: Exception | None = None) -> None:
        self.esito = esito
        self.guasto = guasto
        self.chiamate: list[tuple[str, dict]] = []
        self.domande: list[str] = []

    @property
    def conosciuti(self) -> int:
        return 1

    def schemi_per(self, ammessi):
        schema = {
            "type": "function",
            "function": {"name": "prova__studi", "description": "studi aperti",
                         "parameters": {"type": "object", "properties": {}}},
        }
        if ammessi is None or "prova__studi" in ammessi:
            return [schema]
        return []

    def conosce(self, nome: str) -> bool:
        return nome == "prova__studi"

    def scheda_di(self, nome: str):
        from app.mcpclient.registry import Scheda

        return Scheda(quando=QUANDO, dopo_il_risultato=DOPO)

    def chi_risponde_di(self, nome: str) -> str:
        return CHI

    def etichetta_di(self, nome: str) -> str:
        return "Cerco gli studi aperti"

    async def chiama(self, nome: str, argomenti: dict, domanda: str = ""):
        self.chiamate.append((nome, argomenti))
        self.domande.append(domanda)
        if self.guasto:
            raise self.guasto
        return self.esito


def risposta(text: str) -> list[dict[str, Any]]:
    return [
        {"type": "token", "text": text},
        {"type": "message", "message": {"role": "assistant", "content": text}},
    ]


async def esegui(agent: Agent, domanda: str = "x", storia=None, traccia=None):
    messaggi = list(storia or []) + [{"role": "user", "content": domanda}]
    return [e async for e in agent.run(messaggi, traccia)]


def _lecito(recupero: Recupero, slug: str) -> str:
    return next(iter(recupero.indice.collegamenti[slug]))


def _mostrato(eventi) -> str:
    return "".join(e["text"] for e in eventi if e["type"] == "token")


# ---------- il turno ----------

async def test_senza_recupero_la_risposta_passa():
    eventi = await esegui(Agent(FakeLLM([risposta("ciao")])))
    assert [e["type"] for e in eventi if e["type"] in ("token", "done", "error")] == ["token", "done"]


async def test_il_prompt_di_sistema_lo_mette_il_ciclo():
    llm = FakeLLM([risposta("ok")])
    await esegui(Agent(llm))
    assert llm.conversations[0][0]["role"] == "system"


async def test_errore_del_modello_chiude_il_turno():
    eventi = await esegui(Agent(FakeLLM([], raises=LLMUnavailable("spento"))))
    assert eventi[-1]["type"] == "error"
    assert eventi[-1]["code"] == "llm_unavailable"
    # Il passo aperto si chiude prima dell'errore: il widget non resta con un
    # pallino che gira su «Scrivo la risposta».
    assert eventi[-2] == {"type": "tool_end", "tool": "risposta", "ok": False}


async def test_ogni_passo_si_annuncia_e_si_misura(recupero):
    """Roberto, provando il widget: «ci mette tanto tempo a rispondere…
    magari dando più feedback». Chi aspetta vede ogni passo, anche la
    scrittura e il controllo delle fonti, che sono la parte lunga."""
    llm = FakeLLM([risposta("Su questo non abbiamo nulla.")])
    traccia = Traccia()
    eventi = await esegui(Agent(llm, recupero), "che cos'è la propoli?", traccia=traccia)
    passi = [e["tool"] for e in eventi if e["type"] == "tool_start"]
    assert passi == ["wiki", "risposta", "verifica"]
    # Ogni passo iniziato si chiude.
    chiusi = [e["tool"] for e in eventi if e["type"] == "tool_end"]
    assert chiusi == passi
    assert set(traccia.tempi) == {"wiki", "risposta", "verifica"}
    assert all(v >= 0 for v in traccia.tempi.values())


async def test_la_seconda_stesura_si_annuncia_come_correzione(recupero):
    llm = FakeLLM([
        risposta("Vedi ([Inventata](https://sito.test/inventata/), 2020)."),
        risposta("Su questo non abbiamo nulla."),
    ])
    eventi = await esegui(Agent(llm, recupero), "che cos'è la propoli?")
    etichette = [e["label"] for e in eventi if e["type"] == "tool_start"]
    assert "Correggo una citazione" in etichette


# ---------- il recupero ----------

async def test_le_pagine_pertinenti_finiscono_nel_contesto(recupero):
    """Nessuno le sceglie: e' il codice a metterle li'."""
    lecito = _lecito(recupero, "propoli")
    llm = FakeLLM([risposta(f"La propoli ([Fonte]({lecito}), 2022).")])
    traccia = Traccia()
    await esegui(Agent(llm, recupero), "che cos'è la propoli?", traccia=traccia)
    assert "propoli" in traccia.pagine_recuperate
    assert "propoli" in llm.conversations[0][-1]["content"]
    assert traccia.rimedi == 0


async def test_recupera_anche_la_pagina_che_l_agente_non_apriva(recupero):
    """«Come posso sostenere l'associazione?»: il ciclo a strumenti leggeva la
    pagina dell'associazione e non apriva quella che si chiama «contributi»."""
    contesto = recupero.per("come posso sostenere l'associazione?")
    assert "contributi" in contesto.pagine


async def test_le_pagine_arrivano_etichettate_per_tipo(recupero):
    contesto = recupero.per("qualcuno racconta la sua storia con lo sciame?")
    assert "PAGINA DI ARGOMENTO" in contesto.testo
    assert "RACCONTO DI UNA PERSONA" in contesto.testo


async def test_le_citazioni_arrivano_gia_pronte(recupero):
    """Farle estrarre dalla prosa produceva prime stesure senza fonti."""
    contesto = recupero.per("che cos'è la propoli?")
    assert "COLLEGAMENTI DA USARE" in contesto.testo


# ---------- lo strumento lo sceglie il modello ----------
#
# Ogni turno con degli strumenti comincia con una chiamata che fa solo questo:
# il modello dice quale strumento serve, o «nessuno». Nei test e' il primo
# giro del modello finto.

SCEGLIE = risposta("prova__studi")
NESSUNO = risposta("nessuno")


async def test_senza_registro_non_si_sceglie_niente(recupero):
    llm = FakeLLM([risposta("Su questo non abbiamo nulla.")])
    await esegui(Agent(llm, recupero), "che cos'è la propoli?")
    # Una chiamata sola, la risposta: niente scelta e niente strumenti.
    assert len(llm.conversations) == 1
    assert llm.offerti == [0]


async def test_la_scelta_vede_la_scheda_e_non_le_pagine(recupero):
    llm = FakeLLM([NESSUNO, risposta("Su questo non abbiamo nulla.")])
    await esegui(Agent(llm, recupero, mcp=FintoRegistro()), "che cos'è la propoli?")
    sistema, domanda = llm.conversations[0]
    assert "prova__studi" in sistema["content"]
    assert QUANDO[0] in sistema["content"]
    assert domanda["content"] == "che cos'è la propoli?"
    assert "PAGINE DELLA DOCUMENTAZIONE" not in sistema["content"]


async def test_la_scelta_vede_anche_la_domanda_prima(recupero):
    """«e vicino a Napoli?» da sola non dice di cosa si parla."""
    llm = FakeLLM([NESSUNO, risposta("ok")])
    storia = [
        {"role": "user", "content": "quali centri curano il glioblastoma?"},
        {"role": "assistant", "content": "Alcuni centri."},
    ]
    await esegui(Agent(llm, recupero, mcp=FintoRegistro()), "e vicino a Napoli?", storia=storia)
    domanda = llm.conversations[0][1]["content"]
    assert "quali centri" in domanda and "vicino a Napoli" in domanda


async def test_gli_strumenti_non_si_offrono_alla_risposta(recupero):
    """La scelta e' gia' fatta: il modello che risponde non ne riceve."""
    llm = FakeLLM([NESSUNO, risposta("Su questo non abbiamo nulla.")])
    await esegui(Agent(llm, recupero, mcp=FintoRegistro()), "che cos'è la propoli?")
    assert llm.offerti == [0, 0]


async def test_se_non_ne_sceglie_nessuno_risponde_la_wiki(recupero):
    from app.mcpclient.riduzione import Ridotto

    registro = FintoRegistro(esito=Ridotto(testo="non richiesto"))
    llm = FakeLLM([NESSUNO, risposta("Su questo non abbiamo nulla.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "che cos'è la propoli?", traccia=traccia
    )
    assert registro.chiamate == []
    assert traccia.scelta == "nessuno"
    assert "PAGINE DELLA DOCUMENTAZIONE" in llm.conversations[1][-1]["content"]
    assert [e["type"] for e in eventi][-1] == "done"


async def test_se_lo_sceglie_lo_chiama_il_codice(recupero):
    """Misurato alla Fase 6: con le pagine davanti, ai casi sui centri il
    modello non chiamava niente, quattro volte su quattro — e rispondeva che
    vicino a Napoli non c'e' nessun centro, mentre il registro ne conosce uno
    con quattordici studi aperti. Qui sceglie senza pagine davanti."""
    from app.mcpclient.riduzione import Ridotto

    registro = FintoRegistro(
        esito=Ridotto(testo="Pascale — Napoli · 14 studi", indirizzi=set())
    )
    llm = FakeLLM([SCEGLIE, risposta("A Napoli c'è il Pascale.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "c'è un centro vicino a napoli?",
        traccia=traccia,
    )
    # Con gli argomenti fissi della scheda, e la domanda per la riduzione.
    assert registro.chiamate == [("prova__studi", {})]
    assert registro.domande == ["c'è un centro vicino a napoli?"]
    assert traccia.strumenti == ["prova__studi"]
    assert traccia.chiamate[0]["ok"] is True
    contesto = llm.conversations[1][-1]["content"]
    assert "Pascale — Napoli · 14 studi" in contesto
    assert [e["type"] for e in eventi][-1] == "done"


async def test_se_lo_sceglie_la_wiki_non_si_cerca(recupero):
    """O lo strumento o la wiki: le pagine non entrano, e non si cercano."""
    from app.mcpclient.riduzione import Ridotto

    registro = FintoRegistro(esito=Ridotto(testo="NCT01 — uno studio", indirizzi=set()))
    llm = FakeLLM([SCEGLIE, risposta("C'è NCT01.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "ci sono studi aperti?", traccia=traccia
    )
    assert traccia.pagine_recuperate == []
    assert not any(e.get("tool") == "wiki" for e in eventi)
    testi = [str(m.get("content")) for m in llm.conversations[1]]
    assert not any("PAGINE DELLA DOCUMENTAZIONE" in t for t in testi)


async def test_il_modello_puo_scrivere_il_nome_senza_server(recupero):
    from app.mcpclient.riduzione import Ridotto

    registro = FintoRegistro(esito=Ridotto(testo="NCT01", indirizzi=set()))
    llm = FakeLLM([risposta("`studi`"), risposta("C'è NCT01.")])
    await esegui(Agent(llm, recupero, mcp=registro), "ci sono studi aperti?")
    assert registro.chiamate == [("prova__studi", {})]


async def test_un_nome_inventato_vale_nessuno(recupero):
    registro = FintoRegistro()
    llm = FakeLLM([risposta("prova__inventato"), risposta("Su questo non abbiamo nulla.")])
    eventi = await esegui(Agent(llm, recupero, mcp=registro), "ci sono studi aperti?")
    assert registro.chiamate == []
    assert [e["type"] for e in eventi][-1] == "done"


async def test_se_la_scelta_fallisce_si_va_sulla_wiki(recupero):
    """Una risposta dalle pagine e' meglio di un turno che non risponde."""

    class SceltaGiu(FakeLLM):
        async def stream(self, messages, tools=None, compito="risposta"):
            if not self.conversations:
                self.conversations.append(list(messages))
                self.offerti.append(0)
                raise LLMUnavailable("giu'")
            async for e in super().stream(messages, tools, compito):
                yield e

    registro = FintoRegistro()
    llm = SceltaGiu([risposta("Su questo non abbiamo nulla.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "che cos'è la propoli?", traccia=traccia
    )
    assert registro.chiamate == []
    assert traccia.scelta.startswith("[")
    assert "PAGINE DELLA DOCUMENTAZIONE" in llm.conversations[1][-1]["content"]
    assert [e["type"] for e in eventi][-1] == "done"


async def test_l_indirizzo_del_registro_diventa_citabile(recupero):
    """Si cita solo cio' che e' stato dato: un indirizzo del registro vale
    perche' il registro lo ha appena consegnato, non perche' esiste."""
    from app.mcpclient.riduzione import Ridotto

    url = "https://clinicaltrials.gov/study/NCT99"
    registro = FintoRegistro(esito=Ridotto(testo="NCT99", indirizzi={url}))
    llm = FakeLLM([SCEGLIE, risposta("C'è lo studio NCT99 " + url)])
    eventi = await esegui(Agent(llm, recupero, mcp=registro), "ci sono studi aperti?")
    assert _mostrato(eventi).strip().endswith(url)
    assert [e["type"] for e in eventi][-1] == "done"


async def test_una_pagina_citata_accanto_allo_strumento_non_passa(recupero):
    """Roberto, provando il widget: alla fine parlava della Fondazione
    Musella, che non c'entrava. Quando uno strumento risponde, la risposta e'
    solo sua: una pagina citata non e' lecita."""
    from app.mcpclient.riduzione import Ridotto

    studio = "https://clinicaltrials.gov/study/NCT01"
    pagina = _lecito(recupero, "propoli")
    registro = FintoRegistro(esito=Ridotto(testo="NCT01 — uno studio", indirizzi={studio}))
    llm = FakeLLM([
        SCEGLIE,
        risposta(f"C'è [NCT01]({studio}). Vedi anche ([Pagina]({pagina}), 2022)."),
        risposta(f"C'è [NCT01]({studio})."),
    ])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "ci sono studi aperti?", traccia=traccia
    )
    mostrato = _mostrato(eventi)
    assert studio in mostrato
    assert pagina not in mostrato
    assert traccia.rimedi == 1


async def test_se_lo_strumento_non_risponde_non_si_ripiega_sulla_wiki(recupero):
    """Roberto: se si chiama uno strumento si prende solo quello, e la wiki
    non entra. Quando il registro non risponde lo si dice, e basta."""
    from app.llm.client import LLMUnavailable as Giu

    registro = FintoRegistro(guasto=Giu("giu'"))
    llm = FakeLLM([SCEGLIE, risposta("Il registro adesso non risponde: riprova più tardi.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero, mcp=registro), "ci sono studi aperti?", traccia=traccia
    )
    assert [e["type"] for e in eventi][-1] == "done"
    assert traccia.chiamate[0]["ok"] is False
    fine = [e for e in eventi if e["type"] == "tool_end" and e["tool"] == "prova__studi"]
    assert fine and fine[0]["ok"] is False
    contesto = llm.conversations[1][-1]["content"]
    assert "PAGINE DELLA DOCUMENTAZIONE" not in contesto
    assert "non ha risposto" in contesto
    assert "riprova" in _mostrato(eventi)


async def test_uno_strumento_muto_si_chiama_per_nome(recupero):
    registro = FintoRegistro(guasto=TimeoutError())
    llm = FakeLLM([SCEGLIE, risposta("Il registro di prova non ha risposto.")])
    await esegui(Agent(llm, recupero, mcp=registro), "ci sono studi aperti?")
    assert "Il registro di prova non ha risposto" in llm.conversations[1][-1]["content"]


async def test_un_installazione_che_non_lo_elenca_non_lo_vede(recupero):
    """Senza strumenti visibili non c'e' niente da scegliere: niente chiamata."""
    llm = FakeLLM([risposta("Su questo non abbiamo nulla.")])
    agent = Agent(llm, recupero, mcp=FintoRegistro())
    messaggi = [{"role": "user", "content": "ci sono studi aperti?"}]
    async for _ in agent.run(messaggi, Traccia(), strumenti_ammessi=[]):
        pass
    assert len(llm.conversations) == 1


# ---------- le istruzioni dello strumento stanno nella sua scheda ----------

async def test_dopo_il_risultato_arriva_l_istruzione_della_scheda(recupero):
    """Cosa fare del risultato dipende dallo strumento: il motore aggiunge la
    sua scheda alle istruzioni generali, dopo il risultato."""
    from app.mcpclient.riduzione import Ridotto

    registro = FintoRegistro(esito=Ridotto(testo="NCT01 — uno studio", indirizzi=set()))
    llm = FakeLLM([SCEGLIE, risposta("C'è NCT01.")])
    await esegui(Agent(llm, recupero, mcp=registro), "ci sono studi aperti?")
    contesto = llm.conversations[1][-1]["content"]
    assert DOPO in contesto
    assert CHI.upper() in contesto
    assert contesto.index("NCT01 — uno studio") < contesto.index(DOPO)


def test_la_scelta_si_legge_dal_codice():
    from app.agent.prompts import strumento_scelto

    nomi = ["reg__aperti", "reg__centri"]
    assert strumento_scelto("reg__centri", nomi) == "reg__centri"
    assert strumento_scelto("centri", nomi) == "reg__centri"
    assert strumento_scelto("**reg__aperti**\n", nomi) == "reg__aperti"
    assert strumento_scelto("nessuno", nomi) == ""
    assert strumento_scelto("Nessuno.", nomi) == ""
    assert strumento_scelto("nessuno: reg__centri non serve", nomi) == ""
    assert strumento_scelto("", nomi) == ""
    assert strumento_scelto("reg__altro", nomi) == ""


def test_uno_strumento_senza_quando_si_presenta_con_la_descrizione():
    from app.agent.prompts import scegli_strumento

    testo = scegli_strumento([("reg__x", "fa una cosa", ()), ("reg__y", "", ("quando serve y",))])
    assert "reg__x: fa una cosa" in testo
    assert "- quando serve y" in testo


# ---------- un periodico si legge per data ----------

def _numeri(contesto) -> list[str]:
    return [s for s in contesto.pagine if s.startswith("novita-dall-apiario")]


async def test_le_ultime_novita_sono_le_piu_recenti(recupero):
    """La ricerca lessicale non vede la data: «ultime» non compare nei numeri,
    e la risposta mescolava il 2025 con il 2021."""
    numeri = _numeri(recupero.per("quali sono le ultime novità dall'apiario?"))
    assert numeri == sorted(numeri, key=_data(recupero), reverse=True)
    assert numeri == _numeri(recupero.per("le novità più recenti"))


async def test_per_data_si_prendono_proprio_gli_ultimi(recupero):
    tutti = [
        slug for slug, page in recupero.indice.pagine.items()
        if page.tipo == "notiziario"
    ]
    attesi = sorted(tutti, key=_data(recupero), reverse=True)
    numeri = _numeri(recupero.per("quali sono le ultime novità?"))
    assert numeri == attesi[: len(numeri)]


async def test_un_argomento_batte_la_data(recupero):
    """«Le ultime novità sulla melata» resta una ricerca per argomento: la
    melata non compare nell'ultimo numero, e ordinare per data la perderebbe.
    Nel pack gbm era la metformina."""
    numeri = _numeri(recupero.per("ultime novità sulla melata"))
    assert numeri
    testo = "".join(
        recupero.indice.pagina(slug).render().lower() for slug in numeri
    )
    assert "melata" in testo


def _data(recupero):
    schede = recupero._schede_fonti()

    def chiave(slug: str) -> str:
        page = recupero.indice.pagina(slug)
        return min((schede.get(f, ("", "", "", ""))[3] for f in page.fonti), default="")

    return chiave


# ---------- la conversazione ----------

async def test_la_domanda_di_seguito_tiene_il_soggetto():
    """«E gli effetti collaterali?» da sola recupererebbe gli effetti
    collaterali di qualunque cosa."""
    messaggi = [
        {"role": "user", "content": "che cos'è la propoli?"},
        {"role": "assistant", "content": "..."},
        {"role": "user", "content": "e gli effetti collaterali?"},
    ]
    assert "propoli" in query(messaggi)


async def test_il_contesto_non_si_accumula_fra_i_turni(recupero):
    """Fra un turno e l'altro resta solo cio' che e' stato detto: cosi' la
    stessa domanda da' la stessa risposta a prescindere da cosa e' stato
    chiesto prima."""
    lecito = _lecito(recupero, "propoli")
    llm = FakeLLM([risposta(f"Ecco ([Fonte]({lecito}), 2022).")])
    storia = [
        {"role": "user", "content": "che cos'è l'arnia top bar?"},
        {"role": "assistant", "content": "Una risposta precedente."},
    ]
    await esegui(Agent(llm, recupero), "che cos'è la propoli?", storia=storia)
    inviati = llm.conversations[0]
    # La domanda precedente resta, il contesto di allora no.
    assert any("che cos'è l'arnia top bar?" == m["content"] for m in inviati)
    # Il delimitatore compare solo attorno a una pagina recuperata: la frase
    # «PAGINA DI ARGOMENTO» sta anche nel prompt di sistema, che la spiega.
    assert sum("===== PAGINA DI ARGOMENTO" in str(m["content"]) for m in inviati) == 1


async def test_una_citazione_gia_verificata_resta_valida(recupero):
    """Era stata verificata nel turno in cui e' uscita: rifiutarla adesso
    impedirebbe di riprendere una citazione corretta."""
    vecchio = _lecito(recupero, "arnia-top-bar")
    llm = FakeLLM([risposta(f"Come dicevo ([Fonte]({vecchio}), 2021).")])
    storia = [
        {"role": "user", "content": "che cos'è l'arnia top bar?"},
        {"role": "assistant", "content": f"Una cassa ([Fonte]({vecchio}), 2021)."},
    ]
    traccia = Traccia()
    await esegui(Agent(llm, recupero), "e la propoli?", storia=storia, traccia=traccia)
    assert traccia.rimedi == 0


def test_gia_verificati_prende_solo_le_risposte():
    messaggi = [
        {"role": "user", "content": "vedi https://www.esempio.it/finto/"},
        {"role": "assistant", "content": "([T](https://www.esempio.it/vero/), 2021)"},
    ]
    assert gia_verificati(messaggi) == {"https://www.esempio.it/vero/"}


# ---------- l'obbligo di citazione ----------

async def test_una_citazione_inventata_fa_scattare_il_rimedio(recupero):
    lecito = _lecito(recupero, "propoli")
    llm = FakeLLM([
        risposta("Dice così ([Inventata](https://www.sito-che-non-esiste.it/x/), 2024)."),
        risposta(f"Dice così ([Fonte]({lecito}), 2022)."),
    ])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero), "che cos'è la propoli?", traccia=traccia
    )
    mostrato = _mostrato(eventi)
    assert "sito-che-non-esiste" not in mostrato
    assert lecito in mostrato
    assert traccia.rimedi == 1


async def test_se_insiste_la_risposta_non_esce(recupero):
    """Meglio dire che non si può rispondere in modo verificabile, che servire
    un'affermazione senza fonte a chi ha appena ricevuto una diagnosi."""
    llm = FakeLLM([
        risposta("Dice così ([A](https://www.falso.it/1/), 2024)."),
        risposta("Dice così ([B](https://www.falso.it/2/), 2024)."),
    ])
    eventi = await esegui(Agent(llm, recupero), "che cos'è la propoli?")
    mostrato = _mostrato(eventi)
    assert "verificare" in mostrato
    assert "falso.it" not in mostrato


async def test_quando_insiste_arriva_il_ripiego_del_pack(recupero):
    """La risposta scartata poteva essere quella che diceva di chiamare i
    soccorsi: la riga che arriva al suo posto e' del pack, non del motore."""
    wiki = replace(recupero.wiki, ripiego="Riga del pack: chiama il numero di emergenza.")
    llm = FakeLLM([
        risposta("Dice così ([A](https://www.falso.it/1/), 2024)."),
        risposta("Dice così ([B](https://www.falso.it/2/), 2024)."),
    ])
    eventi = await esegui(Agent(llm, recupero, wiki=wiki), "che cos'è la propoli?")
    mostrato = _mostrato(eventi)
    assert "Riga del pack" in mostrato
    assert "falso.it" not in mostrato


async def test_senza_ripiego_resta_la_riga_del_motore(recupero):
    wiki = replace(recupero.wiki, ripiego="")
    llm = FakeLLM([
        risposta("Dice così ([A](https://www.falso.it/1/), 2024)."),
        risposta("Dice così ([B](https://www.falso.it/2/), 2024)."),
    ])
    eventi = await esegui(Agent(llm, recupero, wiki=wiki), "che cos'è la propoli?")
    assert NON_VERIFICABILE in _mostrato(eventi)


async def test_il_testo_non_verificato_non_compare_mai(recupero):
    """Chi legge non deve vedere comparire una risposta e poi sparire."""
    llm = FakeLLM([
        risposta("Il glioblastoma si cura così. " * 30),
        risposta("Non lo so."),
    ])
    eventi = await esegui(Agent(llm, recupero), "come si cura?")
    assert not [e for e in eventi if e["type"] in ("retract", "replace")]
    assert "Il glioblastoma si cura così" not in _mostrato(eventi)


async def test_senza_pagine_recuperate_non_si_pretendono_citazioni(recupero):
    """Se non e' stata trovata nessuna pagina non c'e' niente da citare, e la
    risposta corretta e' dire che non abbiamo nulla."""
    contesto = recupero.per("qualcuno ce l'ha fatta?")
    assert contesto.vuoto
    llm = FakeLLM([risposta("Su questo la nostra documentazione non dice nulla.")])
    traccia = Traccia()
    eventi = await esegui(
        Agent(llm, recupero), "qualcuno ce l'ha fatta?", traccia=traccia
    )
    assert traccia.rimedi == 0
    assert eventi[-1]["type"] == "done"


async def test_quando_non_trova_nulla_mostra_di_cosa_parla_la_wiki(recupero):
    """Il limite della ricerca lessicale, compensato con l'indice come dice la
    constitution: «qualcuno ce l'ha fatta?» non contiene una sola parola del
    corpus, eppure quarantacinque racconti esistono.

    A novembre 2026 e' arrivata la storia di una caregiver che parla di «una
    lingua nuova fatta di esami», e la domanda ha cominciato a recuperare solo
    quella: a chi chiede se qualcuno e' sopravvissuto, il racconto di un
    marito morto dopo nove mesi, per una parola capitata li'. «Fare» era gia'
    fra le parole vuote; i suoi participi no. Questo test resta sulla domanda
    vera perche' e' una domanda che i pazienti fanno."""
    contesto = recupero.per("qualcuno ce l'ha fatta?")
    assert "Nessuna pagina corrisponde" in contesto.testo
    # Con il nome, non con lo slug: il modello ripete cio' che vede.
    assert "La storia di Teresa e del suo primo sciame" in contesto.testo
    assert "la-storia-di-teresa" not in contesto.testo


# ---------- l'avvertenza ----------

# Non sta piu' qui. Attaccata a ogni risposta era rumore che si smette di
# leggere dopo il secondo messaggio: ora e' il benvenuto, una volta sola, e i
# suoi test stanno accanto all'endpoint che la consegna.


async def test_ogni_chiamata_dice_il_suo_compito(recupero):
    """Il ragionamento si accende o si spegne per compito: la scelta e la
    risposta devono dirsi, perche' il profilo le tratta in modo diverso."""
    llm = FakeLLM([NESSUNO, risposta("Su questo non abbiamo nulla.")])
    await esegui(Agent(llm, recupero, mcp=FintoRegistro()), "che cos'è la propoli?")
    assert llm.compiti == ["scelta", "risposta"]
