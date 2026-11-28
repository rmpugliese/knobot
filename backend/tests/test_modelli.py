"""I profili del modello: si sceglie per nome, le chiavi restano nel .env."""
import json

import pytest

from app import config as cfg
from app.config import ProfiloMancante, Settings, applica_profilo, profili

CHIAVE = "KNOBOT_PROVA_CHIAVE_DEL_PROFILO"


@pytest.fixture
def modelli(tmp_path):
    file = tmp_path / "modelli.json"
    file.write_text(json.dumps({
        "//": "un commento",
        "remoto": {
            "//": "un commento del profilo",
            "base_url": "https://llm.esempio.test/v1",
            "modello": "grande",
            "chiave": CHIAVE,
            "temperatura": 0.0,
        },
        "locale": {"base_url": "http://localhost:1234/v1", "modello": ""},
        "senza-indirizzo": {"modello": "x"},
    }), encoding="utf-8")
    return file


def _base(modelli, nome: str) -> Settings:
    return Settings(
        modello=nome, modelli_file=modelli,
        llm_base_url="http://prima/v1", llm_model="prima",
        llm_api_key="chiave-di-prima", llm_temperature=0.2, llm_max_tokens=123,
    )


def test_i_commenti_non_sono_profili(modelli):
    assert set(profili(modelli)) == {"remoto", "locale", "senza-indirizzo"}


def test_senza_profilo_valgono_le_variabili_di_prima(modelli):
    c = applica_profilo(_base(modelli, ""))
    assert (c.llm_base_url, c.llm_model, c.llm_api_key) == ("http://prima/v1", "prima", "chiave-di-prima")


def test_il_profilo_sovrascrive_solo_cio_che_dichiara(modelli, monkeypatch):
    monkeypatch.setenv(CHIAVE, "segreta")
    c = applica_profilo(_base(modelli, "remoto"))
    assert c.llm_base_url == "https://llm.esempio.test/v1"
    assert c.llm_model == "grande"
    assert c.llm_temperature == 0.0
    # La chiave si legge dalla variabile che il profilo nomina, non dal file.
    assert c.llm_api_key == "segreta"
    # Cio' che il profilo non dice resta quello del .env.
    assert c.llm_max_tokens == 123


def test_un_profilo_senza_chiave_tiene_quella_di_prima(modelli):
    c = applica_profilo(_base(modelli, "locale"))
    assert c.llm_model == "" and c.llm_api_key == "chiave-di-prima"


def test_un_profilo_che_non_ce_dice_quali_ci_sono(modelli):
    with pytest.raises(ProfiloMancante, match="locale, remoto, senza-indirizzo"):
        applica_profilo(_base(modelli, "mistral"))


def test_una_chiave_mancante_si_dice_per_nome(modelli, monkeypatch):
    monkeypatch.delenv(CHIAVE, raising=False)
    with pytest.raises(ProfiloMancante, match=CHIAVE):
        applica_profilo(_base(modelli, "remoto"))


def test_un_profilo_senza_indirizzo_non_parte(modelli):
    with pytest.raises(ProfiloMancante, match="base_url"):
        applica_profilo(_base(modelli, "senza-indirizzo"))


def test_usa_profilo_vale_per_il_processo(modelli, monkeypatch):
    monkeypatch.setenv("MODELLI_FILE", str(modelli))
    monkeypatch.setenv(CHIAVE, "segreta")
    # Registrata da monkeypatch, cosi' alla fine torna com'era: usa_profilo
    # scrive nell'ambiente del processo.
    monkeypatch.setenv("MODELLO", "")
    try:
        cfg.usa_profilo("remoto")
        assert cfg.settings().llm_model == "grande"
        assert cfg.settings().modello == "remoto"
    finally:
        cfg.settings.cache_clear()


def test_i_profili_del_motore_non_contengono_segreti():
    """modelli.json sta nel repository: dentro solo i nomi delle variabili."""
    for nome, profilo in profili(cfg.ROOT / "modelli.json").items():
        assert profilo.get("base_url", "").startswith("http"), nome
        campi = {k for k in profilo if not k.startswith("//")}
        assert campi <= {"base_url", "modello", "chiave", "temperatura", "max_tokens", "timeout_s",
                         "parametri", "ragionamento", "senza_ragionamento", "fornitore", "paese"}, nome
        if "chiave" in profilo:
            assert profilo["chiave"].isupper() and "_" in profilo["chiave"], nome


def test_le_righe_scavalcate_dal_profilo_si_dicono(modelli, monkeypatch):
    """Il 21 novembre il .env diceva balanced e il backend girava su top."""
    monkeypatch.setenv(CHIAVE, "segreta")
    monkeypatch.setenv("LLM_MODEL", "balanced")
    monkeypatch.setenv("LLM_API_KEY", "una-chiave-vecchia")
    righe = cfg.ignorate_dal_profilo(_base(modelli, "remoto"))
    assert any("LLM_MODEL=balanced" in r and "remoto" in r for r in righe)
    assert any(r.startswith("LLM_API_KEY") for r in righe)
    # Il valore di una chiave non si scrive mai.
    assert not any("una-chiave-vecchia" in r for r in righe)


def test_senza_profilo_o_con_lo_stesso_valore_niente_avvisi(modelli, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "grande")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_TEMPERATURE", raising=False)
    assert cfg.ignorate_dal_profilo(_base(modelli, "")) == []
    monkeypatch.setenv(CHIAVE, "segreta")
    assert not any("LLM_MODEL" in r for r in cfg.ignorate_dal_profilo(_base(modelli, "remoto")))


def test_i_parametri_del_profilo_arrivano_nella_richiesta(modelli, monkeypatch):
    """Spegnere il ragionamento e' una chiave diversa per ogni servizio: la
    dichiara il profilo, il client la mette nel corpo della richiesta."""
    import json as _json

    dati = _json.loads(modelli.read_text(encoding="utf-8"))
    dati["locale"]["parametri"] = {"chat_template_kwargs": {"enable_thinking": False}}
    modelli.write_text(_json.dumps(dati), encoding="utf-8")
    c = applica_profilo(_base(modelli, "locale"))
    assert c.llm_parametri == {"chat_template_kwargs": {"enable_thinking": False}}


SPEGNI = {"chat_template_kwargs": {"enable_thinking": False}}


def _con_ragionamento(modelli, ragionamento, senza=SPEGNI):
    import json as _json

    dati = _json.loads(modelli.read_text(encoding="utf-8"))
    dati["locale"]["ragionamento"] = ragionamento
    if senza is not None:
        dati["locale"]["senza_ragionamento"] = senza
    modelli.write_text(_json.dumps(dati), encoding="utf-8")


def test_il_ragionamento_si_sceglie_per_compito(modelli):
    _con_ragionamento(modelli, {"scelta": True, "risposta": False})
    c = applica_profilo(_base(modelli, "locale"))
    assert (c.llm_ragiona_scelta, c.llm_ragiona_risposta, c.llm_ragiona_wiki) == (True, False, True)
    assert c.llm_senza_ragionamento == SPEGNI


def test_spegnerlo_senza_dire_come_non_parte(modelli):
    _con_ragionamento(modelli, {"risposta": False}, senza=None)
    with pytest.raises(ProfiloMancante, match="senza_ragionamento"):
        applica_profilo(_base(modelli, "locale"))


def test_un_compito_sconosciuto_si_dice(modelli):
    _con_ragionamento(modelli, {"riassunto": False})
    with pytest.raises(ProfiloMancante, match="scelta, risposta, wiki"):
        applica_profilo(_base(modelli, "locale"))


def test_il_client_spegne_il_ragionamento_solo_dove_detto():
    """Il corpo della richiesta, compito per compito."""
    import asyncio
    import json as _json

    import httpx

    from app.llm.client import LLMClient

    corpi = []

    def risponde(request):
        corpi.append(_json.loads(request.content))
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')

    client = LLMClient(
        "http://x/v1", "k", "m", client=httpx.AsyncClient(transport=httpx.MockTransport(risponde)),
        ragiona={"scelta": True, "risposta": False}, senza_ragionamento=SPEGNI,
    )

    async def due():
        for compito in ("scelta", "risposta", "wiki"):
            async for _ in client.stream([{"role": "user", "content": "x"}], compito=compito):
                pass

    asyncio.run(due())
    assert ["chat_template_kwargs" in c for c in corpi] == [False, True, False]
