"""Il modello dal cruscotto: profilo, ragionamento, chiavi, prova del collegamento."""
from __future__ import annotations

import asyncio
import json
import os

import httpx
import pytest

from app.admin import modello
from app.admin import conoscenza
from app.config import settings, settings_wiki, usa_profilo
from tests.test_cruscotto import _entra, hash_password, PASSWORD, SEGRETO

CHIAVE = "sk-segretissima-123"
SPENTO = "http://127.0.0.1:9/v1"  # nessuno ascolta: la prova fallisce subito


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    modelli = tmp_path / "modelli.json"
    modelli.write_text(json.dumps({
        "//": "profili di prova",
        "uno": {
            "base_url": SPENTO, "modello": "m-uno", "chiave": "UNO_KEY",
            "senza_ragionamento": {"spegni": True},
            "ragionamento": {"scelta": True, "risposta": True, "wiki": True},
        },
        "due": {"//": "senza chiave", "base_url": SPENTO, "modello": "m-due"},
    }, indent=2), encoding="utf-8")
    env = tmp_path / ".env"
    env.write_text("MODELLO=uno\nALTRO=resta\n", encoding="utf-8")
    os.chmod(env, 0o600)
    monkeypatch.setattr(modello, "ENV", env)
    monkeypatch.setenv("MODELLI_FILE", str(modelli))
    monkeypatch.setenv("MODELLO", "uno")
    monkeypatch.setenv("MODELLO_WIKI", "")
    monkeypatch.setenv("UNO_KEY", "chiave-uno")
    monkeypatch.setenv("MCP_SCALDA", "false")
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    yield modelli, env
    os.environ.pop("DUE_NUOVO_API_KEY", None)
    os.environ.pop("TRE_API_KEY", None)
    settings.cache_clear()


@pytest.fixture
def cruscotto(ambiente, make_client):
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)


def _form(client, url, **campi):
    return client.post(
        url, data=campi,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        follow_redirects=False,
    )


def test_la_pagina_mostra_i_profili_e_non_le_chiavi(cruscotto):
    r = cruscotto.get("/admin/modello")
    assert r.status_code == 200
    assert "uno" in r.text and "due" in r.text and "UNO_KEY" in r.text
    assert "c'è nel .env" in r.text
    assert "chiave-uno" not in r.text


def test_cambiare_profilo_vale_al_turno_dopo_senza_riavvio(cruscotto, ambiente):
    _, env = ambiente
    app = cruscotto.app
    prima = app.state.agent.llm if hasattr(app.state.agent, "llm") else None
    r = _form(cruscotto, "/admin/modello/attiva", profilo="due")
    assert r.status_code == 303
    assert settings().modello == "due" and settings().llm_model == "m-due"
    assert app.state.llm.model == "m-due"
    assert app.state.agent.llm is app.state.llm and app.state.llm is not prima
    righe = env.read_text().splitlines()
    assert "MODELLO='due'" in righe and "ALTRO=resta" in righe
    assert (env.stat().st_mode & 0o777) == 0o600
    assert " · due</span>" in cruscotto.get("/admin/modello").text  # la testata dice il profilo attivo


def test_un_profilo_senza_chiave_nel_env_non_si_attiva(cruscotto, ambiente, monkeypatch):
    modelli, env = ambiente
    dati = json.loads(modelli.read_text())
    dati["due"]["chiave"] = "MANCA_KEY"
    modelli.write_text(json.dumps(dati))
    monkeypatch.delenv("MANCA_KEY", raising=False)
    r = _form(cruscotto, "/admin/modello/attiva", profilo="due")
    assert r.status_code == 200 and "MANCA_KEY" in r.text
    assert settings().modello == "uno"
    assert "MODELLO=uno" in env.read_text()


def test_spegnere_il_ragionamento(cruscotto, ambiente):
    modelli, _ = ambiente
    r = _form(cruscotto, "/admin/modello/ragionamento", profilo="uno", scelta="si", wiki="si")
    assert r.status_code == 303
    dati = json.loads(modelli.read_text())
    assert dati["uno"]["ragionamento"] == {"scelta": True, "risposta": False, "wiki": True}
    assert dati["//"] == "profili di prova"  # i commenti restano
    assert cruscotto.app.state.llm.ragiona["risposta"] is False
    assert settings().llm_ragiona_risposta is False


def test_spegnere_dove_il_profilo_non_dice_come_e_rifiutato(cruscotto, ambiente):
    modelli, _ = ambiente
    prima = modelli.read_text()
    r = _form(cruscotto, "/admin/modello/ragionamento", profilo="due", scelta="si")
    assert r.status_code == 200 and "senza_ragionamento" in r.text
    assert modelli.read_text() == prima


def test_un_profilo_nuovo_con_la_chiave_nel_env_e_mai_in_modelli_json(cruscotto, ambiente):
    modelli, env = ambiente
    r = _form(
        cruscotto, "/admin/modello/nuovo",
        nome="due-nuovo", base_url="https://servizio.example/v1", modello="grande", chiave=CHIAVE,
    )
    assert r.status_code == 303
    testo = modelli.read_text()
    assert CHIAVE not in testo
    assert json.loads(testo)["due-nuovo"] == {
        "base_url": "https://servizio.example/v1", "modello": "grande", "chiave": "DUE_NUOVO_API_KEY",
    }
    assert f"DUE_NUOVO_API_KEY='{CHIAVE}'" in env.read_text()
    pagina = cruscotto.get("/admin/modello").text
    assert CHIAVE not in pagina and "DUE_NUOVO_API_KEY" in pagina
    # Aggiunto, non attivato.
    assert settings().modello == "uno"


def test_un_profilo_nuovo_puo_riusare_una_chiave(cruscotto, ambiente):
    modelli, env = ambiente
    r = _form(cruscotto, "/admin/modello/nuovo", nome="tre", base_url="https://x.example/v1",
              modello="", riusa="UNO_KEY")
    assert r.status_code == 303
    assert json.loads(modelli.read_text())["tre"]["chiave"] == "UNO_KEY"
    assert "TRE_API_KEY" not in env.read_text()


@pytest.mark.parametrize("campi, motivo", [
    ({"nome": "Uno Due", "base_url": "https://x/v1"}, "minuscole"),
    ({"nome": "uno", "base_url": "https://x/v1"}, "già"),
    ({"nome": "tre", "base_url": "ftp://x"}, "http"),
    ({"nome": "tre", "base_url": "https://x/v1", "riusa": "INVENTATA"}, "INVENTATA"),
])
def test_un_profilo_nuovo_sbagliato_e_rifiutato(cruscotto, ambiente, campi, motivo):
    modelli, _ = ambiente
    prima = modelli.read_text()
    r = _form(cruscotto, "/admin/modello/nuovo", modello="", **campi)
    assert r.status_code == 200 and motivo in r.text
    assert modelli.read_text() == prima


def test_una_chiave_rifiutata_non_torna_nella_pagina(cruscotto):
    r = _form(cruscotto, "/admin/modello/nuovo", nome="uno", base_url="https://x/v1",
              modello="", chiave=CHIAVE)
    assert r.status_code == 200 and CHIAVE not in r.text


def test_la_prova_del_collegamento_su_un_servizio_spento(cruscotto):
    r = cruscotto.post("/admin/modello/prova", json={"profilo": "due"})
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is False and "127.0.0.1:9" in d["errore"]
    assert cruscotto.post("/admin/modello/prova", json={"profilo": "nessuno"}).status_code == 404


def test_la_prova_del_collegamento_dice_tempo_e_risposta(ambiente):
    visti = []

    def risponde(request: httpx.Request) -> httpx.Response:
        visti.append(json.loads(request.content))
        corpo = (
            'data: {"choices":[{"delta":{"content":"pronto"}}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=corpo, headers={"Content-Type": "text/event-stream"})

    from app.llm.client import LLMClient
    client = LLMClient(
        SPENTO, "k", "m-uno", client=httpx.AsyncClient(transport=httpx.MockTransport(risponde)),
    )
    d = asyncio.run(modello.prova("uno", client=client))
    assert d["ok"] and d["risposta"] == "pronto" and d["modello"] == "m-uno"
    assert "secondi" in d


def test_la_prova_spegne_il_ragionamento_se_il_profilo_sa_come(ambiente, monkeypatch):
    creati = {}

    def finto(config, **sopra):
        creati.update(sopra)
        raise RuntimeError("basta cosi'")

    monkeypatch.setattr(modello, "dal_profilo", finto)
    with pytest.raises(RuntimeError):
        asyncio.run(modello.prova("uno"))
    assert creati["ragiona"] == {"prova": False}
    with pytest.raises(RuntimeError):
        asyncio.run(modello.prova("due"))
    assert creati["ragiona"] == {"prova": True}


def test_la_prova_di_un_profilo_senza_chiave_dice_cosa_manca(ambiente, monkeypatch):
    monkeypatch.delenv("UNO_KEY")
    d = asyncio.run(modello.prova("uno"))
    assert d["ok"] is False and "UNO_KEY" in d["errore"]


def test_scrivi_variabile_sostituisce_o_aggiunge(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# commento\nA=1\nexport B=2\n")
    modello.scrivi_variabile(env, "B", "tre")
    modello.scrivi_variabile(env, "C", "quattro")
    assert env.read_text() == "# commento\nA=1\nB='tre'\nC='quattro'\n"
    with pytest.raises(modello.NonFatto):
        modello.scrivi_variabile(env, "D", "con'apice")
    with pytest.raises(modello.NonFatto):
        modello.scrivi_variabile(env, "minuscolo", "x")


def test_un_profilo_per_la_wiki_e_uno_per_il_chatbot(cruscotto, ambiente):
    _, env = ambiente
    assert settings_wiki().llm_model == "m-uno"                    # senza scelta: lo stesso
    t = cruscotto.get("/admin/modello").text
    assert "lo stesso del chatbot" in t and "Usa per la wiki" in t
    r = _form(cruscotto, "/admin/modello/wiki", profilo="due")
    assert r.status_code == 303
    assert settings_wiki().llm_model == "m-due" and settings_wiki().modello == "due"
    assert settings().llm_model == "m-uno" and cruscotto.app.state.llm.model == "m-uno"   # il chatbot non cambia
    assert "MODELLO_WIKI='due'" in env.read_text().splitlines() and "MODELLO=uno" in env.read_text()
    t = cruscotto.get("/admin/modello?fatto=wiki").text
    assert "Scelto per la wiki" in t and "Per la wiki, usa lo stesso del chatbot" in t
    e = conoscenza.ambiente(env.parent, settings().modello, settings().modello_wiki)
    assert (e["MODELLO"], e["MODELLO_WIKI"]) == ("uno", "due")    # i lavori partono con i due profili
    r = _form(cruscotto, "/admin/modello/wiki", profilo="")
    assert r.status_code == 303 and settings_wiki().llm_model == "m-uno"
    assert "MODELLO_WIKI=" in env.read_text().splitlines()


def test_un_profilo_per_la_wiki_che_non_regge_non_si_sceglie(cruscotto, ambiente):
    _, env = ambiente
    r = _form(cruscotto, "/admin/modello/wiki", profilo="nessuno")
    assert r.status_code == 200 and "Il profilo nessuno non c" in r.text
    assert settings_wiki().llm_model == "m-uno" and "MODELLO_WIKI" not in env.read_text()


def test_il_profilo_dei_comandi_della_wiki(ambiente):
    usa_profilo("due", wiki=True)
    assert settings_wiki().llm_model == "m-due" and settings().llm_model == "m-uno"


def test_dove_gira_un_profilo_si_scrive_dalla_pagina(cruscotto, ambiente):
    modelli, _ = ambiente
    t = cruscotto.get("/admin/modello").text
    assert "Dove gira" in t and "<strong>Manca:</strong>" in t        # «uno» e' in uso e non lo dice
    r = _form(cruscotto, "/admin/modello/dove", profilo="uno", fornitore="  Un   fornitore ", paese="Francia (UE)")
    assert r.status_code == 303
    dati = json.loads(modelli.read_text())
    assert (dati["uno"]["fornitore"], dati["uno"]["paese"]) == ("Un fornitore", "Francia (UE)")
    assert dati["//"] == "profili di prova" and dati["uno"]["chiave"] == "UNO_KEY"
    assert "<strong>Manca:</strong>" not in cruscotto.get("/admin/modello").text
    r = _form(cruscotto, "/admin/modello/dove", profilo="uno", fornitore="", paese="Francia (UE)")
    assert "fornitore" not in json.loads(modelli.read_text())["uno"]   # vuoto: si toglie


@pytest.mark.parametrize("campi, frase", [
    ({"profilo": "nessuno", "fornitore": "x", "paese": "y"}, "Il profilo nessuno non c"),
    ({"profilo": "uno", "fornitore": "x" * 121, "paese": "y"}, "al massimo 120 caratteri"),
])
def test_dove_gira_scritto_male_non_si_salva(cruscotto, ambiente, campi, frase):
    modelli, _ = ambiente
    prima = modelli.read_text()
    r = _form(cruscotto, "/admin/modello/dove", **campi)
    assert r.status_code == 200 and frase in r.text and modelli.read_text() == prima


def test_un_profilo_nuovo_puo_dire_dove_gira(cruscotto, ambiente):
    modelli, _ = ambiente
    r = _form(cruscotto, "/admin/modello/nuovo", nome="tre", base_url=SPENTO, modello="m",
              fornitore="Noi", paese="Italia")
    assert r.status_code == 303
    assert json.loads(modelli.read_text())["tre"] == {"base_url": SPENTO, "modello": "m",
                                                     "fornitore": "Noi", "paese": "Italia"}


def test_dove_girano_i_modelli_in_uso(ambiente, monkeypatch):
    from app.config import dove_girano
    modelli, _ = ambiente
    dati = json.loads(modelli.read_text())
    dati["uno"].update(fornitore="Uno Srl", paese="Italia")
    modelli.write_text(json.dumps(dati))
    settings.cache_clear()
    assert dove_girano() == [{"uso": "chatbot", "profilo": "uno", "fornitore": "Uno Srl", "paese": "Italia"}]
    monkeypatch.setenv("MODELLO_WIKI", "due")
    settings.cache_clear()
    fuori = dove_girano()
    assert [f["uso"] for f in fuori] == ["chatbot", "wiki"] and fuori[1]["fornitore"] == ""
    assert not any(SPENTO in str(f) or "UNO_KEY" in str(f) for f in fuori)   # niente indirizzi, niente chiavi
    monkeypatch.setenv("MODELLO_WIKI", "uno")
    settings.cache_clear()
    assert len(dove_girano()) == 1                                    # lo stesso: non si ripete


def test_il_limite_di_token_si_scrive_dalla_pagina(cruscotto, ambiente):
    """Un modello che ragiona molto finisce i token prima di scrivere: il
    limite si alza dal cruscotto, senza toccare modelli.json a mano."""
    modelli, _ = ambiente
    t = cruscotto.get("/admin/modello").text
    assert "Limite di token" in t and "vuoto: 8000" in t
    r = _form(cruscotto, "/admin/modello/token", profilo="uno", max_tokens="16000")
    assert r.status_code == 303
    dati = json.loads(modelli.read_text())
    assert dati["uno"]["max_tokens"] == 16000
    assert dati["//"] == "profili di prova" and dati["uno"]["chiave"] == "UNO_KEY"
    assert settings().llm_max_tokens == 16000                       # il profilo attivo, subito
    assert 'value="16000"' in cruscotto.get("/admin/modello").text
    _form(cruscotto, "/admin/modello/token", profilo="uno", max_tokens="")
    assert "max_tokens" not in json.loads(modelli.read_text())["uno"]   # vuoto: quello del .env
    assert settings().llm_max_tokens == 8000


def test_il_limite_di_token_vale_per_la_wiki(cruscotto, ambiente, monkeypatch):
    _form(cruscotto, "/admin/modello/token", profilo="due", max_tokens="12000")
    monkeypatch.setenv("MODELLO_WIKI", "due")
    assert settings_wiki().llm_max_tokens == 12000                  # il prossimo lavoro lo legge


@pytest.mark.parametrize("campi, frase", [
    ({"profilo": "nessuno", "max_tokens": "16000"}, "Il profilo nessuno non c"),
    ({"profilo": "uno", "max_tokens": "tanti"}, "numero intero"),
    ({"profilo": "uno", "max_tokens": "10"}, "va da 256"),
    ({"profilo": "uno", "max_tokens": "999999"}, "va da 256"),
])
def test_un_limite_di_token_sbagliato_non_si_salva(cruscotto, ambiente, campi, frase):
    modelli, _ = ambiente
    prima = modelli.read_text()
    r = _form(cruscotto, "/admin/modello/token", **campi)
    assert r.status_code == 200 and frase in r.text and modelli.read_text() == prima


def test_un_profilo_nuovo_puo_dire_il_limite_di_token(cruscotto, ambiente):
    modelli, _ = ambiente
    r = _form(cruscotto, "/admin/modello/nuovo", nome="tre", base_url=SPENTO, modello="m",
              max_tokens="16.000")
    assert r.status_code == 303
    assert json.loads(modelli.read_text())["tre"] == {"base_url": SPENTO, "modello": "m", "max_tokens": 16000}
