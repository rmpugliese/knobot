"""Le richieste degli interessati: trovare, esportare e cancellare."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from app.admin import interessati as I
from app.admin.sicurezza import hash_password
from app.config import settings
from app.registro import valutazione as V
from tests.test_cruscotto import PASSWORD, SEGRETO, _entra

FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def _turno(turno, sessione, giorno, domanda):
    return {"tipo": "turno", "turno": turno, "sessione": sessione, "quando": f"{giorno}T10:{turno[-1]}0:00Z",
            "installazione": "sito", "domanda": domanda, "risposta": "Ecco.", "esito": "risposta",
            "strumenti": [], "pagine": [], "tempi": {}}


def _giorno(fa: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=fa)).strftime("%Y-%m-%d")


@pytest.fixture
def cartella(tmp_path):
    """Due giorni di registro: la sessione di Anna attraversa la mezzanotte."""
    ieri, oggi = _giorno(1), _giorno(0)
    c = tmp_path / "logs" / "esempio"
    c.mkdir(parents=True)
    giorni = {
        ieri: [_turno("a1", "anna", ieri, "Mio padre ha la varroa nelle arnie di Gorizia"),
               _turno("b1", "bruno", ieri, "Quando si fa la smielatura?"),
               {"tipo": "feedback", "turno": "a1", "valore": "giu", "quando": f"{ieri}T10:20:00Z"}],
        oggi: [_turno("a2", "anna", oggi, "E per le arnie di mio padre cosa faccio?"),
               {"tipo": "azione", "turno": "a2", "azione": "email", "esito": "inviata", "quando": f"{oggi}T10:30:00Z"},
               _turno("c1", "carla", oggi, "Varroa: quale acido?"),
               {"tipo": "quota", "installazione": "sito", "quando": f"{oggi}T11:00:00Z"}],
    }
    for g, righe in giorni.items():
        (c / f"{g}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in righe) + "{rotta\n")
    v = V.Valutazioni(c)
    v.scrivi({"turno": "a1", "sessione": "anna", "chi": V.MODELLO, "punti": {}})
    v.scrivi({"turno": "c1", "sessione": "carla", "chi": V.MODELLO, "punti": {}})
    return c


def _tutte(c):
    righe = []
    for f in sorted(c.glob("*.jsonl")):
        if f.name[0].isdigit():
            for t in f.read_text().splitlines():
                try:
                    righe.append(json.loads(t))
                except json.JSONDecodeError:
                    pass
    return righe


def test_si_cerca_per_testo_e_per_date(cartella):
    righe = _tutte(cartella)
    assert {s["sessione"] for s in I.cerca(righe, "arnie di")} == {"anna"}
    assert {s["sessione"] for s in I.cerca(righe, "VARROA")} == {"anna", "carla"}
    assert {s["sessione"] for s in I.cerca(righe, "varroa", dal=_giorno(0))} == {"carla"}
    assert {s["sessione"] for s in I.cerca(righe, "", al=_giorno(1))} == {"anna", "bruno"}
    (anna,) = I.cerca(righe, "mio padre")
    assert anna["turni"] == 2 and anna["domande"][0].startswith("Mio padre")   # la sessione intera


def test_l_esportazione_contiene_solo_le_sessioni_scelte(cartella):
    doc = I.esporta(_tutte(cartella), V.Valutazioni(cartella), {"anna"})
    (s,) = doc["sessioni"]
    assert s["sessione"] == "anna" and [t["turno"] for t in s["turni"]] == ["a1", "a2"]
    assert {r["tipo"] for r in s["pollici_e_moduli"]} == {"feedback", "azione"}
    assert [v["turno"] for v in s["valutazioni"]] == ["a1"]
    assert "bruno" not in json.dumps(doc) and "carla" not in json.dumps(doc)


def test_cancellare_toglie_le_sessioni_e_lascia_il_resto(cartella):
    prima = {f.name: f.read_text() for f in cartella.glob("2*.jsonl")}
    conti = I.cancella(cartella, {"anna"}, "  richiesta del 26 novembre  ")
    assert conti == {"sessioni": 1, "turni": 2}
    righe = _tutte(cartella)
    assert not [r for r in righe if r.get("sessione") == "anna" or r.get("turno") in ("a1", "a2")]
    assert {r.get("turno") for r in righe if r["tipo"] == "turno"} == {"b1", "c1"}
    assert any(r["tipo"] == "quota" for r in righe)
    # La riga rotta non era di nessuno: resta.
    for nome, testo in prima.items():
        assert (cartella / nome).read_text().endswith("{rotta\n")
    assert set(V.Valutazioni(cartella).ultime()) == {"c1"}
    (traccia,) = I.storico(cartella)
    assert traccia["sessioni"] == 1 and traccia["turni"] == 2 and traccia["motivo"] == "richiesta del 26 novembre"
    testo = (cartella / I.CANCELLAZIONI).read_text()
    assert "anna" not in testo and "padre" not in testo
    assert oct((cartella / I.CANCELLAZIONI).stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("sessioni, motivo", [({"anna"}, "   "), (set(), "richiesta")])
def test_senza_motivo_o_senza_sessioni_non_si_cancella(cartella, sessioni, motivo):
    prima = [f.read_text() for f in sorted(cartella.glob("*.jsonl"))]
    with pytest.raises(ValueError):
        I.cancella(cartella, sessioni, motivo)
    assert [f.read_text() for f in sorted(cartella.glob("*.jsonl"))] == prima


def test_un_errore_a_meta_non_lascia_un_file_troncato(cartella, monkeypatch):
    prima = {f.name: f.read_text() for f in cartella.glob("2*.jsonl")}
    vero = os.replace
    chiamate = []

    def a_meta(da, a):
        chiamate.append(a)
        if len(chiamate) == 2:
            raise OSError("disco pieno")
        return vero(da, a)

    monkeypatch.setattr(I.os, "replace", a_meta)
    with pytest.raises(OSError):
        I.cancella(cartella, {"anna"}, "richiesta")
    # Il primo giorno e' riscritto per intero, il secondo e' com'era: nessuno a meta'.
    dopo = {f.name: f.read_text() for f in cartella.glob("2*.jsonl")}
    primo, secondo = sorted(prima)
    assert "anna" not in dopo[primo] and dopo[primo].endswith("{rotta\n")
    assert dopo[secondo] == prima[secondo]


# ---------- le pagine ----------

@pytest.fixture
def cruscotto(cartella, make_client, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(cartella.parent))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    assert client.app.state.registro.cartella == cartella
    _entra(client)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_dalla_ricerca_all_esportazione(cruscotto):
    t = cruscotto.get("/admin/interessati?testo=arnie+di").text
    assert "1 sessione" in t and 'value="anna"' in t and 'value="bruno"' not in t
    r = cruscotto.post("/admin/interessati/esporta", headers=FORM, content=urlencode({"sessioni": "anna"}))
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert [s["sessione"] for s in r.json()["sessioni"]] == ["anna"]
    assert cruscotto.post("/admin/interessati/esporta", headers=FORM, content="").status_code == 422


def test_la_cancellazione_passa_dalla_conferma(cruscotto, cartella):
    scelte = urlencode([("sessioni", "anna"), ("sessioni", "carla")])
    t = cruscotto.post("/admin/interessati/conferma", headers=FORM, content=scelte).text
    assert "<strong>2 sessioni</strong>" in t and "<strong>3 turni</strong>" in t and "Non si recuperano" in t
    # Senza la conferma, o senza il motivo, niente.
    assert cruscotto.post("/admin/interessati/cancella", headers=FORM,
                          content=scelte + "&motivo=x").status_code == 422
    r = cruscotto.post("/admin/interessati/cancella", headers=FORM, content=scelte + "&conferma=si&motivo=")
    assert r.status_code == 422 and "Scrivi il motivo" in r.text
    assert len(I.cerca(_tutte(cartella), "varroa")) == 2
    r = cruscotto.post("/admin/interessati/cancella", headers=FORM, follow_redirects=False,
                       content=scelte + "&conferma=si&motivo=richiesta+via+email")
    assert r.status_code == 303 and r.headers["location"] == "/admin/interessati?fatto=2-3"
    assert I.cerca(_tutte(cartella), "varroa") == []
    t = cruscotto.get("/admin/interessati?fatto=2-3").text
    assert "Cancellate 2 sessioni (3 turni)" in t and "richiesta via email" in t
    assert cruscotto.get("/admin/conversazioni/anna").status_code == 404
    assert cruscotto.get("/admin/conversazioni/bruno").status_code == 200


@pytest.mark.parametrize("metodo, url", [("get", "/admin/interessati"), ("post", "/admin/interessati/esporta"),
                                         ("post", "/admin/interessati/conferma"), ("post", "/admin/interessati/cancella")])
def test_vogliono_l_accesso(make_client, metodo, url):
    client = make_client()
    assert getattr(client, metodo)(url, follow_redirects=False).status_code == 303
    client.__exit__(None, None, None)
