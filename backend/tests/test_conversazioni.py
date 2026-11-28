"""Le conversazioni nel cruscotto: i filtri su un registro scritto a mano."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from app.admin import conversazioni as C
from app.admin.sicurezza import hash_password
from app.config import settings
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra


def _turno(turno, sessione, quando, domanda, esito="risposta", **altro):
    return {"tipo": "turno", "turno": turno, "sessione": sessione, "quando": quando,
            "installazione": "sito", "domanda": domanda, "risposta": f"Risposta a {domanda}",
            "esito": esito, "citazioni": 1, "scelta": "", "strumenti": [], "pagine": ["api"],
            "rimedi": 0, "motivi": [], "tempi": {"wiki": 0.5, "risposta": 2.0}, **altro}


RIGHE = [
    _turno("t1", "s1", "2026-11-20T10:00:00Z", "Cos'è la propoli?"),
    _turno("t2", "s1", "2026-11-20T10:01:00Z", "E il miele?", esito="ripiego"),
    _turno("t3", "s2", "2026-11-21T09:00:00Z", "Quando si raccoglie il MIELE?"),
    {"tipo": "feedback", "turno": "t2", "valore": "su", "quando": "2026-11-20T10:02:00Z"},
    # Ci ha ripensato: vale l'ultimo.
    {"tipo": "feedback", "turno": "t2", "valore": "giu", "quando": "2026-11-21T08:00:00Z"},
    {"tipo": "feedback", "turno": "t3", "valore": "su", "quando": "2026-11-21T09:01:00Z"},
]


def test_i_turni_portano_il_loro_pollice_e_il_tempo():
    t = C.turni(RIGHE)
    assert [x["turno"] for x in t] == ["t3", "t2", "t1"]
    assert {x["turno"]: x["pollice"] for x in t} == {"t1": "", "t2": "giu", "t3": "su"}
    assert t[0]["secondi"] == 2.5


@pytest.mark.parametrize("filtri, attesi", [
    ({}, ["t3", "t2", "t1"]),
    ({"esito": "ripiego"}, ["t2"]),
    ({"pollice": "giu"}, ["t2"]),
    ({"pollice": "nessuno"}, ["t1"]),
    ({"testo": "miele"}, ["t3", "t2"]),
    ({"testo": "MIELE", "pollice": "su"}, ["t3"]),
    ({"testo": "Risposta a Cos'è"}, ["t1"]),
])
def test_i_filtri(filtri, attesi):
    assert [t["turno"] for t in C.filtra(C.turni(RIGHE), **filtri)] == attesi


def test_una_sessione_e_in_ordine():
    assert [t["turno"] for t in C.sessione(C.turni(RIGHE), "s1")] == ["t1", "t2"]
    assert C.sessione(C.turni(RIGHE), "nessuna") == []


@pytest.fixture
def con_registro(make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    oggi = datetime.now(timezone.utc)
    cartella = client.app.state.registro.cartella
    cartella.mkdir(parents=True, exist_ok=True)
    for giorni_fa, righe in ((0, [RIGHE[2], RIGHE[5]]), (3, RIGHE[:2] + [RIGHE[3]])):
        giorno = (oggi - timedelta(days=giorni_fa)).strftime("%Y-%m-%d")
        (cartella / f"{giorno}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in righe), encoding="utf-8"
        )
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_l_elenco_filtra_per_giorni(con_registro):
    oggi = con_registro.get("/admin/conversazioni?giorni=0").text
    assert "Quando si raccoglie" in oggi and "propoli" not in oggi
    settimana = con_registro.get("/admin/conversazioni?giorni=7&esito=ripiego").text
    assert "E il miele?" in settimana and "Quando si raccoglie" not in settimana


def test_la_sessione_si_rilegge_con_la_traccia(con_registro):
    r = con_registro.get("/admin/conversazioni/s1")
    assert r.status_code == 200
    assert r.text.index("Cos&#39;è la propoli?") < r.text.index("E il miele?")
    assert "La traccia" in r.text
    assert con_registro.get("/admin/conversazioni/zzz").status_code == 404


def test_le_conversazioni_vogliono_l_accesso(make_client):
    client = make_client()
    assert client.get("/admin/conversazioni", follow_redirects=False).status_code == 303
    client.__exit__(None, None, None)
