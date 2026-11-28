"""Le statistiche d'uso, contate da un registro scritto a mano."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from html import unescape

import pytest

from app.admin import statistiche as S
from app.admin.sicurezza import hash_password
from app.config import settings
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra


def _turno(turno, sessione, giorno, esito="risposta", installazione="sito", strumenti=(), citazioni=1,
           tempi=None, **altro):
    return {"tipo": "turno", "turno": turno, "sessione": sessione, "quando": f"{giorno}T10:00:00Z",
            "installazione": installazione, "domanda": f"Domanda {turno}", "risposta": "Ecco.",
            "esito": esito, "citazioni": citazioni, "strumenti": list(strumenti), "pagine": [],
            "tempi": tempi if tempi is not None else {"wiki": 0.5, "risposta": 2.0}, **altro}


def _righe(oggi: str, ieri: str) -> list[dict]:
    return [
        _turno("t1", "s1", ieri, strumenti=["cerca_studi"], tempi={"cerca_studi": 4.0, "risposta": 6.0}),
        _turno("t2", "s1", ieri, esito="ripiego", citazioni=0),
        _turno("t3", "s2", oggi, installazione="altro", azione="email"),
        _turno("t4", "s3", oggi, esito="errore", tempi={}),
        _turno("t5", "s3", oggi, citazioni=0, strumenti=["cerca_studi", "centri"]),
        {"tipo": "feedback", "turno": "t2", "valore": "giu", "quando": f"{ieri}T10:05:00Z"},
        {"tipo": "feedback", "turno": "t1", "valore": "su", "quando": f"{ieri}T10:05:00Z"},
        {"tipo": "azione", "turno": "t3", "azione": "email", "esito": "inviata", "quando": f"{oggi}T10:06:00Z"},
        {"tipo": "quota", "installazione": "altro", "quando": f"{oggi}T11:00:00Z"},
        {"tipo": "quota", "installazione": "altro", "quando": f"{oggi}T11:01:00Z"},
    ]


def test_i_conti():
    s = S.calcola(_righe("2026-11-25", "2026-11-24"))
    assert s["turni"] == 5 and s["conversazioni"] == 3
    assert s["esiti"] == {"risposta": 3, "ripiego": 1, "errore": 1}
    assert (s["con_citazioni"], s["risposte"]) == (2, 3)
    assert s["strumenti"] == [("cerca_studi", 2), ("centri", 1)]
    assert s["pollici"] == {"su": 1, "giu": 1, "nessuno": 3}
    assert s["azioni"] == {"inviata": 1}
    assert s["quote"] == 2
    giorni = {g.nome: g for g in s["giorni"]}
    assert (giorni["2026-11-24"].turni, giorni["2026-11-24"].conversazioni, giorni["2026-11-24"].ripieghi) == (2, 1, 1)
    assert (giorni["2026-11-25"].turni, giorni["2026-11-25"].errori, giorni["2026-11-25"].quote) == (3, 1, 2)
    inst = {g.nome: g for g in s["installazioni"]}
    assert (inst["sito"].turni, inst["altro"].turni, inst["altro"].quote) == (4, 1, 2)


def test_i_tempi():
    s = S.calcola(_righe("2026-11-25", "2026-11-24"))
    # Turni con risposta o ripiego: 10, 2.5, 2.5, 2.5 secondi; l'errore no.
    assert s["tempo_mediano"] == 2.5 and s["tempo_90"] == 10.0
    passi = {p.nome: p for p in s["passi"]}
    assert [p.nome for p in s["passi"]] == ["cerca_studi", "risposta", "wiki"]   # il piu' lungo per primo
    assert (passi["cerca_studi"].turni, passi["cerca_studi"].mediana) == (1, 4.0)
    assert passi["risposta"].turni == 4


@pytest.mark.parametrize("valori, p, atteso", [
    ([], 90, 0.0), ([3.0], 90, 3.0), ([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 90, 9), ([1, 2, 3, 4], 50, 2),
])
def test_percentile(valori, p, atteso):
    assert S.percentile(valori, p) == atteso


def test_un_registro_vuoto():
    s = S.calcola([])
    assert s["turni"] == 0 and s["tempo_mediano"] == 0.0 and s["passi"] == [] and s["giorni"] == []


# ---------- la pagina ----------

@pytest.fixture
def con_registro(make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    ora = datetime.now(timezone.utc)
    oggi, ieri = ora.strftime("%Y-%m-%d"), (ora - timedelta(days=1)).strftime("%Y-%m-%d")
    cartella = client.app.state.registro.cartella
    cartella.mkdir(parents=True, exist_ok=True)
    righe = _righe(oggi, ieri)
    per_giorno: dict[str, list[dict]] = {}
    for r in righe:
        per_giorno.setdefault(r["quando"][:10], []).append(r)
    for giorno, rr in per_giorno.items():
        testo = "".join(json.dumps(r) + "\n" for r in rr)
        if giorno == ieri:
            testo += "{una riga rotta\n"
        (cartella / f"{giorno}.jsonl").write_text(testo, encoding="utf-8")
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _turni_nella_pagina(html: str) -> int:
    return int(re.search(r"(\d+) turni su", html).group(1))


def test_la_pagina_e_i_suoi_link(con_registro):
    r = con_registro.get("/admin/statistiche?giorni=7")
    assert r.status_code == 200
    html = r.text
    assert "minuti con la quota superata" in html and "<code>cerca_studi</code>" in html
    # Ogni link verso le conversazioni porta allo stesso numero di turni.
    link = re.findall(r'<a href="(/admin/conversazioni\?[^"]+)">(\d+)</a>', html)
    assert len(link) >= 10
    for url, n in link:
        assert _turni_nella_pagina(con_registro.get(unescape(url)).text) == int(n), url


def test_un_periodo_vuoto_lo_dice(con_registro):
    for f in con_registro.app.state.registro.cartella.iterdir():
        f.unlink()
    assert "Nessuna conversazione negli ultimi 30 giorni" in con_registro.get("/admin/statistiche").text


def test_le_statistiche_vogliono_l_accesso(make_client):
    client = make_client()
    assert client.get("/admin/statistiche", follow_redirects=False).status_code == 303
    client.__exit__(None, None, None)
