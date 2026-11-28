"""La valutazione delle conversazioni: il modello propone, una persona decide."""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from app.admin import conoscenza as C
from app.admin.sicurezza import hash_password
from app.config import settings
from app.llm.client import LLMProtocolError, LLMUnavailable
from app.registro import valutazione as V
from app.registro.scrittore import Registro
from tests.pacco import PACK
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra

FORM = {"Content-Type": "application/x-www-form-urlencoded"}
BUONO = ("RISPOSTA: bene — risponde\nCITAZIONI: male — nessuna fonte\n"
         "REGOLE: bene — nessun problema\nCONOSCENZA: manca — la wiki non ne parla")


# ---------- leggere il giudizio ----------

def test_un_giudizio_si_legge():
    g = V.leggi_giudizio(BUONO)
    assert g["punti"] == {"risposta": "bene", "citazioni": "male", "regole": "bene"}
    assert g["motivi"]["citazioni"] == "nessuna fonte"
    assert g["manca"] is True and g["motivo_conoscenza"] == "la wiki non ne parla"
    assert V.peggiore(g["punti"]) == "male"


def test_anche_scritto_con_il_grassetto_e_le_maiuscole():
    g = V.leggi_giudizio("**Risposta**: Da rivedere - troppo vaga\n**CITAZIONI:** bene\nRegole: BENE\nConoscenza: c'è")
    assert g["punti"] == {"risposta": "da rivedere", "citazioni": "bene", "regole": "bene"}
    assert g["motivi"]["risposta"] == "troppo vaga" and g["manca"] is False


@pytest.mark.parametrize("testo", ["", "Mi sembra una buona risposta.", "RISPOSTA: ottima"])
def test_un_giudizio_illeggibile_e_da_rivedere_non_bene(testo):
    g = V.leggi_giudizio(testo)
    assert g["punti"]["risposta"] == "da rivedere"
    assert "non si legge" in g["motivi"]["risposta"]
    assert V.peggiore(g["punti"]) == "da rivedere"


def test_la_domanda_al_giudice_porta_regole_pagine_e_turno():
    testo = V.domanda_al_giudice({"domanda": "D?", "risposta": "R.", "strumenti": ["x"]},
                                 "", [("pericolo", "Se c'e' pericolo,\n  il 112.")])
    assert "- pericolo: Se c'e' pericolo, il 112." in testo and "(nessuna pagina)" in testo
    assert "LA DOMANDA\nD?" in testo and "LA RISPOSTA\nR." in testo and "STRUMENTI CHIAMATI: x" in testo


def test_oltre_il_tetto_ogni_pagina_perde_la_sua_parte():
    """Con un taglio unico, la quarta pagina di cinque non arrivava al
    giudice, che segnava come inventato cio' che c'era (prova del 26 novembre)."""
    corte = ["uno", "due"]
    assert V.pagine_per_il_giudice(corte) == "uno\n\ndue"
    lunghe = [f"PAGINA {n} " + "x" * 9000 for n in range(5)]
    testo = V.pagine_per_il_giudice(lunghe, tetto=30000)
    assert all(f"PAGINA {n} " in testo for n in range(5))
    assert testo.count("[…pagina tagliata qui]") == 5 and len(testo) < 31000


# ---------- il file ----------

def test_vale_l_ultimo_giudizio_e_la_pulizia_segue_il_registro(tmp_path):
    v = V.Valutazioni(tmp_path / "pack")
    v.scrivi({"turno": "t1", "chi": V.MODELLO, "punti": {"risposta": "male"}})
    v.scrivi({"turno": "t1", "chi": V.PERSONA, "punti": {"risposta": "bene"}})
    v.scrivi({"turno": "t2", "chi": V.MODELLO, "punti": {}})
    assert v.ultime()["t1"]["chi"] == V.PERSONA and len(v.tutte()) == 3
    assert oct(v.file.stat().st_mode & 0o777) == "0o600"
    # Una riga vecchia se ne va con la conservazione del registro.
    righe = v.file.read_text().splitlines()
    vecchia = json.loads(righe[0]) | {"quando": "2020-01-01T00:00:00Z"}
    v.file.write_text("\n".join([json.dumps(vecchia), *righe[1:]]) + "\n")
    Registro(tmp_path, "pack", giorni=90).pulisci(date.today())
    assert [r["turno"] for r in v.tutte()] == ["t1", "t2"]


# ---------- il lavoro ----------

# Una parola per domanda: il raggruppamento ignora «t1», troppo corta.
PAROLE = {"t1": "api", "t2": "miele", "t3": "cera", "t4": "favo"}


def _t(turno, sessione, quando, esito="risposta", pollice=None, pagine=("varroa",)):
    righe = [{"tipo": "turno", "turno": turno, "sessione": sessione, "quando": quando,
              "installazione": "sito", "domanda": f"Domanda {turno} {PAROLE[turno]}", "risposta": "Ecco.",
              "esito": esito, "citazioni": 0, "strumenti": [], "pagine": list(pagine), "tempi": {}}]
    if pollice:
        righe.append({"tipo": "feedback", "turno": turno, "valore": pollice, "quando": quando})
    return righe


@pytest.fixture
def registro(tmp_path, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    settings.cache_clear()
    ora = datetime.now(timezone.utc)
    oggi = ora.strftime("%Y-%m-%d")
    q = ora.strftime("%Y-%m-%dT%H:%M:%SZ")
    reg = Registro(tmp_path / "logs", "esempio")
    reg.cartella.mkdir(parents=True)
    righe = [*_t("t1", "s1", q, pollice="giu"), *_t("t2", "s1", q), *_t("t3", "s2", q, esito="errore"),
             *_t("t4", "s3", q, esito="ripiego", pollice="giu")]
    (reg.cartella / f"{oggi}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in righe))
    yield reg
    settings.cache_clear()


def test_il_lavoro_giudica_i_turni_scelti_e_non_li_rimanda(registro, capsys):
    mandati = []

    def giudice(sistema, utente):
        mandati.append(utente)
        return BUONO

    assert V.main(["--pollice", "giu"], completa=giudice) == 0
    assert len(mandati) == 2 and "Varroa" in mandati[0]      # la pagina recuperata va al giudice
    giudizi = V.Valutazioni(registro.cartella).ultime()
    assert set(giudizi) == {"t1", "t4"} and giudizi["t1"]["chi"] == V.MODELLO
    assert "2 male" in capsys.readouterr().out
    # Al secondo lancio, i turni gia' giudicati si saltano; l'errore non si giudica mai.
    assert V.main([], completa=giudice) == 0
    assert len(mandati) == 3
    assert set(V.Valutazioni(registro.cartella).ultime()) == {"t1", "t2", "t4"}


def test_un_servizio_giu_si_ferma_e_il_lancio_dopo_riprende(registro, capsys):
    risposte = iter([BUONO, LLMUnavailable("giu")])

    def a_meta(sistema, utente):
        r = next(risposte)
        if isinstance(r, Exception):
            raise r
        return r

    assert V.main([], completa=a_meta) == 1
    assert "riprende da qui" in capsys.readouterr().out
    assert len(V.Valutazioni(registro.cartella).ultime()) == 1
    assert V.main([], completa=lambda s, u: BUONO) == 0
    assert len(V.Valutazioni(registro.cartella).ultime()) == 3


def test_una_richiesta_rifiutata_e_da_rivedere(registro):
    def rifiuta(sistema, utente):
        raise LLMProtocolError("troppo lunga", status=400)

    assert V.main(["--limite", "1"], completa=rifiuta) == 0
    (g,) = V.Valutazioni(registro.cartella).ultime().values()
    assert V.peggiore(g["punti"]) == "da rivedere"


# ---------- il cruscotto ----------

@pytest.fixture
def cruscotto(registro, make_client, monkeypatch):
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_la_pagina_dice_cosa_manda_e_a_quale_modello(cruscotto):
    t = cruscotto.get("/admin/valutazione?giorni=7&pollice=giu").text
    assert "<strong>2</strong> turni" in t and "<strong>2</strong> ancora da giudicare" in t
    assert f"<strong>{settings().llm_model}</strong>" in t and "Manda 2 turni al modello" in t
    V.Valutazioni(cruscotto.app.state.registro.cartella).scrivi(
        {"turno": "t1", "sessione": "s1", "chi": V.MODELLO, **V.leggi_giudizio(BUONO)})
    t = cruscotto.get("/admin/valutazione?giorni=7&pollice=giu").text
    assert "<strong>1</strong> ancora da giudicare" in t and "Da confermare (1)" in t
    assert "manca la conoscenza" in t


def test_una_persona_corregge_e_vince(cruscotto):
    v = V.Valutazioni(cruscotto.app.state.registro.cartella)
    v.scrivi({"turno": "t1", "sessione": "s1", "chi": V.MODELLO, **V.leggi_giudizio(BUONO)})
    assert "proposto dal modello" in cruscotto.get("/admin/conversazioni/s1").text
    r = cruscotto.post("/admin/valutazione/turno", headers=FORM, follow_redirects=False, content=urlencode(
        {"turno": "t1", "sessione": "s1", "risposta": "bene", "citazioni": "bene", "regole": "bene",
         "nota": "  la fonte  c'era "}))
    assert r.status_code == 303 and r.headers["location"] == "/admin/conversazioni/s1?fatto=t1#t1"
    g = v.ultime()["t1"]
    assert g["chi"] == V.PERSONA and V.peggiore(g["punti"]) == "bene"
    assert g["manca"] is False and g["nota"] == "la fonte c'era" and g["prima"] == V.MODELLO
    assert "confermato da una persona" in cruscotto.get("/admin/conversazioni/s1").text
    assert "Da confermare (0)" in cruscotto.get("/admin/valutazione").text


@pytest.mark.parametrize("campi, codice", [
    ({"turno": "nessuno", "risposta": "bene", "citazioni": "bene", "regole": "bene"}, 404),
    ({"turno": "t1", "risposta": "ottima", "citazioni": "bene", "regole": "bene"}, 422),
])
def test_un_giudizio_sbagliato_non_si_scrive(cruscotto, campi, codice):
    r = cruscotto.post("/admin/valutazione/turno", headers=FORM, content=urlencode(campi))
    assert r.status_code == codice
    assert V.Valutazioni(cruscotto.app.state.registro.cartella).tutte() == []


def test_si_lancia_solo_dalla_sua_pagina_con_i_filtri(cruscotto, monkeypatch):
    assert cruscotto.post("/admin/conoscenza/lavoro/valuta").status_code == 404
    assert 'data-lavoro="valuta"' not in cruscotto.get("/admin/conoscenza").text
    lanciati = []

    async def avvia(argomenti, ambiente):
        lanciati.append(argomenti)
        return await asyncio.create_subprocess_exec(
            "true", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

    monkeypatch.setattr(C.Lavori, "_avvia", staticmethod(avvia))
    r = cruscotto.post("/admin/valutazione/lancia", headers=FORM, follow_redirects=False,
                       content=urlencode({"giorni": "30", "pollice": "giu", "testo": "varroa"}))
    assert r.status_code == 303
    assert lanciati == [("-m", "backend.app.registro.valutazione", "--giorni", "30",
                         "--pollice", "giu", "--testo", "varroa")]
    lavori = cruscotto.app.state.lavori
    fine = time.time() + 10
    while lavori.occupato and time.time() < fine:
        time.sleep(0.05)
    assert not lavori.occupato


@pytest.mark.parametrize("url", ["/admin/valutazione"])
def test_la_valutazione_vuole_l_accesso(make_client, url):
    client = make_client()
    assert client.get(url, follow_redirects=False).status_code == 303
    assert client.post("/admin/valutazione/turno", follow_redirects=False).status_code == 303
    client.__exit__(None, None, None)


# ---------- dopo il giudizio: i contenuti mancanti e il banco ----------

def test_la_pagina_dei_contenuti_mancanti(cruscotto):
    t = cruscotto.get("/admin/mancanti").text
    assert "Domanda t4" in t and "1 nel ripiego" in t           # il ripiego c'e' sempre
    assert "Domanda t1" not in t
    v = V.Valutazioni(cruscotto.app.state.registro.cartella)
    v.scrivi({"turno": "t1", "sessione": "s1", "chi": V.MODELLO, **V.leggi_giudizio(BUONO)})
    assert "Domanda t1" not in cruscotto.get("/admin/mancanti").text   # il modello solo propone
    cruscotto.post("/admin/valutazione/turno", headers=FORM, content=urlencode(
        {"turno": "t1", "sessione": "s1", "risposta": "bene", "citazioni": "bene", "regole": "bene", "manca": "si"}))
    t = cruscotto.get("/admin/mancanti").text
    assert "Domanda t1" in t and "1 conoscenza mancante" in t
    assert "- Domanda t1 api (1 volta, l'ultima il" in t


def test_un_turno_diventa_una_riga_del_banco_da_rivedere(cruscotto):
    from app.agent.misura import leggi_casi

    pack = settings().pack_path
    prima = (pack / "casi.md").read_text()
    r = cruscotto.get("/admin/casi?dal_turno=t1")
    assert r.status_code == 200 and "una riga nuova, presa dalla conversazione" in r.text
    riga = "- domanda-t1-api | Domanda t1 api | nessuno | | | dalla conversazione del"
    assert riga in r.text
    assert (pack / "casi.md").read_text() == prima                     # non si salva da solo
    nuovo = prima.rstrip("\n") + "\n" + riga + " oggi\n"
    (pack / "prova.md").write_text(nuovo)
    assert leggi_casi(pack / "prova.md")[-1].domanda == "Domanda t1 api"
    assert cruscotto.get("/admin/casi?dal_turno=nessuno").status_code == 404


def test_un_id_gia_preso_prende_un_numero():
    from app.admin.il_pack import caso_dal_turno

    turno = {"domanda": "Chi è | il presidente?", "strumenti": ["a", "b"], "quando": "2026-11-26T10:00:00Z"}
    assert caso_dal_turno(turno, "") == "- chi-e-il-presidente | Chi è / il presidente? | a+b | | | dalla conversazione del 2026-11-26: da rivedere"
    gia = "- chi-e-il-presidente | x | nessuno | | |\n- chi-e-il-presidente-2 | x | nessuno | | |"
    assert caso_dal_turno(turno, gia).startswith("- chi-e-il-presidente-3 |")
