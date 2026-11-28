"""Gli strumenti dal cruscotto (Fase 11, gruppo 4)."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

import pytest

from app.admin import modello, strumenti as S
from app.config import settings
from tests.pacco import PACK
from tests.test_azione_email import VOCE as EMAIL
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra, hash_password

SEGRETISSIMO = "Bearer tok-segretissimo-42"
SPENTO = "http://127.0.0.1:9/sse"


@pytest.fixture
def copia(tmp_path, monkeypatch) -> Path:
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    raw = json.loads((pack / "mcp_servers.json").read_text())
    raw["servers"].append({
        "name": "registro", "transport": "sse", "url": SPENTO,
        "headers": {"Authorization": "Bearer ${VECCHIO_TOKEN}"},
        "tools": {"cerca": {"quando": ["una situazione"], "dopo_il_risultato": "Cita.",
                            "riduzione": {"voci": "x"}, "etichetta": "Cerco"}},
    })
    raw["servers"].append(EMAIL)
    (pack / "mcp_servers.json").write_text(json.dumps(raw, ensure_ascii=False))
    env = tmp_path / ".env"
    env.write_text("ALTRO=resta\n")
    monkeypatch.setattr(modello, "ENV", env)
    yield pack
    os.environ.pop("NUOVO_AUTHORIZATION", None)


def _file(pack):
    return json.loads((pack / "mcp_servers.json").read_text())


def _server(pack, nome):
    return next(s for s in _file(pack)["servers"] if s["name"] == nome)


def test_l_elenco_legge_server_schede_e_azioni(copia):
    voci = {v.nome: v for v in S.elenco(copia, None)}
    assert voci["registro"].da_qui and voci["registro"].intestazioni == {"Authorization": "Bearer ${VECCHIO_TOKEN}"}
    assert voci["esempio"].tipo == "stdio" and not voci["esempio"].da_qui
    assert voci["posta"].tipo == "email" and voci["posta"].destinatario == "info@esempio.test"
    assert [t.nome for t in voci["registro"].strumenti] == ["cerca"]


def test_un_server_nuovo_con_il_segreto_nel_env(copia):
    S.salva_server(copia, originale="", nome="nuovo", trasporto="sse", url="https://mcp.esempio.test/sse",
                   descrizione="Un registro", chi_risponde="il registro nuovo",
                   intestazioni=[("Authorization", SEGRETISSIMO)])
    voce = _server(copia, "nuovo")
    assert voce["headers"] == {"Authorization": "${NUOVO_AUTHORIZATION}"}
    assert SEGRETISSIMO not in (copia / "mcp_servers.json").read_text()
    assert f"NUOVO_AUTHORIZATION='{SEGRETISSIMO}'" in modello.ENV.read_text()
    assert "ALTRO=resta" in modello.ENV.read_text()


def test_un_valore_vuoto_tiene_quello_di_prima(copia):
    S.salva_server(copia, originale="registro", nome="registro", trasporto="sse", url=SPENTO,
                   descrizione="", chi_risponde="", intestazioni=[("Authorization", "")])
    assert _server(copia, "registro")["headers"] == {"Authorization": "Bearer ${VECCHIO_TOKEN}"}
    assert _server(copia, "registro")["tools"]["cerca"]["riduzione"] == {"voci": "x"}


@pytest.mark.parametrize("cambio, parola", [
    ({"nome": "Con Spazi"}, "minuscole"),
    ({"trasporto": "stdio"}, "sse"),
    ({"url": "ftp://x"}, "http"),
    ({"originale": "", "nome": "registro"}, "c'è già"),
    ({"originale": "esempio", "nome": "esempio"}, "nel file"),
    ({"originale": "posta", "nome": "posta"}, "nel file"),
])
def test_cosa_non_si_salva_da_qui(copia, cambio, parola):
    prima = (copia / "mcp_servers.json").read_text()
    argomenti = {"originale": "registro", "nome": "registro", "trasporto": "sse", "url": SPENTO,
                 "descrizione": "", "chi_risponde": "", "intestazioni": [], **cambio}
    with pytest.raises(S.NonFatto) as exc:
        S.salva_server(copia, **argomenti)
    assert parola in str(exc.value)
    assert (copia / "mcp_servers.json").read_text() == prima


def test_la_scheda_cambia_e_il_resto_resta(copia):
    S.salva_scheda(copia, "registro", "cerca", {"etichetta": "Guardo", "quando": "uno\r\n\r\ndue",
                                                "dopo_il_risultato": "Riporta.", "negato": ""})
    scheda = _server(copia, "registro")["tools"]["cerca"]
    assert scheda["quando"] == ["uno", "due"] and scheda["etichetta"] == "Guardo"
    assert scheda["riduzione"] == {"voci": "x"} and "negato" not in scheda


def test_una_scheda_che_rompe_il_pack_non_si_salva(copia):
    prima = (copia / "mcp_servers.json").read_text()
    with pytest.raises(S.NonSalvato):
        S.salva_scheda(copia, "registro", "cerca", {"quando": "", "dopo_il_risultato": ""})
    assert (copia / "mcp_servers.json").read_text() == prima


def test_spento_e_riacceso_il_registro_si_ricarica(copia):
    class Stato:
        mcp = None
        agent = type("A", (), {"mcp": None})()

    stato = Stato()
    S.accendi(copia, "posta", False)
    r = asyncio.run(S.ricarica(stato, copia))
    assert "posta__scrivi" not in r.schemi_visibili(None) and stato.agent.mcp is r
    S.accendi(copia, "posta", True)
    r = asyncio.run(S.ricarica(stato, copia))
    assert "posta__scrivi" in r.schemi_visibili(None)
    assert "registro" in r.errori      # spento davvero: resta col suo errore


def test_la_prova_di_un_server_che_non_risponde(copia):
    d = asyncio.run(S.prova("sse", SPENTO, [("Authorization", SEGRETISSIMO)], attesa_s=5))
    assert d["ok"] is False and "tok-segretissimo" not in d["errore"]
    assert asyncio.run(S.prova("stdio", "x", []))["ok"] is False


@pytest.fixture
def cruscotto(copia, monkeypatch, make_client):
    monkeypatch.setenv("PACK_DIR", str(copia))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    monkeypatch.setenv("MCP_SCALDA", "false")
    settings.cache_clear()
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _form(client, url, campi):
    from urllib.parse import urlencode
    return client.post(url, content=urlencode(campi, doseq=True),
                       headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)


def test_dal_cruscotto_un_server_nuovo_vale_al_turno_dopo(cruscotto, copia):
    pagina = cruscotto.get("/admin/strumenti")
    assert pagina.status_code == 200 and "registro" in pagina.text and "email della piattaforma" in pagina.text
    r = _form(cruscotto, "/admin/strumenti/server", {
        "originale": "", "nome": "nuovo", "trasporto": "sse", "url": SPENTO,
        "intestazione_nome": ["Authorization", ""], "intestazione_valore": [SEGRETISSIMO, ""],
    })
    assert r.status_code == 303
    assert "nuovo" in cruscotto.app.state.mcp.servers
    assert cruscotto.app.state.agent.mcp is cruscotto.app.state.mcp
    assert SEGRETISSIMO not in cruscotto.get("/admin/strumenti").text


def test_dal_cruscotto_un_errore_torna_nella_pagina_senza_segreti(cruscotto):
    r = _form(cruscotto, "/admin/strumenti/server", {
        "originale": "", "nome": "Con Spazi", "trasporto": "sse", "url": SPENTO,
        "intestazione_nome": ["Authorization"], "intestazione_valore": [SEGRETISSIMO],
    })
    assert r.status_code == 200 and "minuscole" in r.text and SEGRETISSIMO not in r.text


# ---------- l'email dal cruscotto (gruppo 5) ----------

def test_i_campi_dal_modulo_seguono_le_righe():
    tutti = {
        "campo_nome": ["telefono", "", "argomento", "vecchio"],
        "campo_etichetta": ["Telefono", "", "Argomento", "Da togliere"],
        "campo_tipo": ["telefono", "testo", "scelta", "testo"],
        "campo_obbligatorio": ["no", "no", "si", "no"],
        "campo_dal_modello": ["no", "no", "si", "no"],
        "campo_opzioni": ["", "", "soci, corsi ,altro", ""],
        "campo_togli": ["no", "no", "no", "si"],
    }
    assert S.campi_dal_modulo(tutti) == [
        {"nome": "telefono", "etichetta": "Telefono", "tipo": "telefono"},
        {"nome": "argomento", "etichetta": "Argomento", "tipo": "scelta", "obbligatorio": True,
         "dal_modello": True, "opzioni": ["soci", "corsi", "altro"]},
    ]


def test_l_email_si_cambia_e_il_campo_nuovo_arriva_nel_modulo(copia):
    S.salva_email(copia, originale="posta", nome="posta", destinatario="nuova@esempio.test",
                  prefisso="", informativa="Servono a risponderti.",
                  campi=[{"nome": "telefono", "etichetta": "Telefono", "tipo": "telefono"}])
    voce = _server(copia, "posta")
    assert voce["destinatario"] == "nuova@esempio.test" and "oggetto_prefisso" not in voce
    assert voce["tools"]["scrivi"]["quando"] == ["chi vuole scrivere a chi gestisce il sito"]

    class Stato:
        mcp = None
        agent = None

    r = asyncio.run(S.ricarica(Stato(), copia))
    nomi = [c.nome for c in r.azione_di("posta__scrivi").campi]
    assert nomi == ["nome", "email", "oggetto", "messaggio", "telefono", "consenso"]


def test_un_email_nuova_parte_con_il_suo_quando(copia):
    raw = _file(copia)
    raw["servers"] = [s for s in raw["servers"] if s.get("tipo") != "email"]
    (copia / "mcp_servers.json").write_text(json.dumps(raw))
    S.salva_email(copia, originale="", nome="posta", destinatario="a@esempio.test", prefisso="[x]",
                  informativa="Servono a risponderti.", campi=[])
    voce = _server(copia, "posta")
    assert voce["tipo"] == "email" and voce["tools"]["scrivi"]["quando"] == [S.QUANDO_EMAIL]


def test_un_email_sbagliata_non_si_salva(copia):
    prima = (copia / "mcp_servers.json").read_text()
    with pytest.raises(S.NonSalvato) as exc:
        S.salva_email(copia, originale="posta", nome="posta", destinatario="non-un-indirizzo",
                      prefisso="", informativa=" ", campi=[{"nome": "email", "tipo": "testo"}])
    assert len(exc.value.problemi) >= 3
    assert (copia / "mcp_servers.json").read_text() == prima


def test_la_posta_nel_env_e_la_password_non_si_rilegge(copia, monkeypatch):
    for v in ("SMTP_HOST", "SMTP_PORT", "SMTP_UTENTE", "SMTP_MITTENTE", "SMTP_PASSWORD"):
        monkeypatch.setenv(v, "")
    S.salva_posta({"smtp_host": "smtp.esempio.test", "smtp_port": "465", "smtp_utente": "bot",
                   "smtp_mittente": "bot@esempio.test", "smtp_password": "pw-segretissima"})
    env = modello.ENV.read_text()
    assert "SMTP_HOST='smtp.esempio.test'" in env and "SMTP_PASSWORD='pw-segretissima'" in env
    attuale = S.posta_attuale()
    assert attuale["password"] is True and "pw-segretissima" not in json.dumps(attuale)
    S.salva_posta({"smtp_host": "cartella", "smtp_port": "587", "smtp_password": ""})
    assert "SMTP_PASSWORD='pw-segretissima'" in modello.ENV.read_text()  # vuota, resta
    with pytest.raises(S.NonFatto):
        S.salva_posta({"smtp_host": "smtp esempio", "smtp_port": "587"})
    settings.cache_clear()


def test_la_prova_di_invio_scrive_nella_cartella(copia, tmp_path, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "cartella")
    monkeypatch.setenv("SMTP_MITTENTE", "bot@esempio.test")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    settings.cache_clear()

    class Stato:
        mcp = None
        agent = None
        pack = copia

    stato = Stato()
    asyncio.run(S.ricarica(stato, copia))
    d = asyncio.run(S.prova_invio(stato, "posta"))
    assert d["ok"] and ".eml" in d["messaggio"]
    [eml] = list((tmp_path / "logs" / "esempio" / "posta").glob("*.eml"))
    assert "To: info@esempio.test" in eml.read_text()
    assert asyncio.run(S.prova_invio(stato, "inesistente"))["ok"] is False
    settings.cache_clear()


def test_la_pagina_mostra_la_posta_senza_password(cruscotto, monkeypatch):
    monkeypatch.setenv("SMTP_PASSWORD", "pw-da-non-mostrare")
    settings.cache_clear()
    _entra(cruscotto)
    pagina = cruscotto.get("/admin/strumenti").text
    assert "La posta" in pagina and "pw-da-non-mostrare" not in pagina
    assert "Manda una prova" in pagina and "I campi del modulo" in pagina
