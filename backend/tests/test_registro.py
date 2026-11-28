"""Il registro delle conversazioni: cosa arriva su disco, e cosa no."""
from __future__ import annotations

from app.registro.redazione import redigi


# ---------- la redazione ----------

def test_un_email_non_arriva_su_disco():
    assert redigi("scrivetemi a mario.rossi+gbm@esempio.it grazie") == "scrivetemi a [email] grazie"


def test_un_email_dentro_un_collegamento():
    assert "mario" not in redigi("[scrivimi](mailto:mario@esempio.it)")


def test_i_telefoni_in_ogni_forma():
    for numero in ("3331234567", "333 123 4567", "+39 333 123 4567", "040-3758111", "0039 040 375 8111"):
        assert redigi(f"chiamatemi al {numero} stasera") == "chiamatemi al [telefono] stasera", numero


def test_un_codice_fiscale():
    assert redigi("il mio CF è RSSMRA80A01L219X") == "il mio CF è [codice fiscale]"
    assert redigi("rssmra80a01l219x") == "[codice fiscale]"


def test_cio_che_non_e_un_contatto_resta():
    """Un codice di studio, un anno, una data, un indirizzo: restano."""
    for testo in (
        "lo studio NCT01234567 è aperto",
        "nel 2024 e nel 2025",
        "dal 22.11.2026 al 30-11-2026",
        "https://clinicaltrials.gov/study/NCT05941234",
        "354 voci, 149227 caratteri",
    ):
        assert redigi(testo) == testo, testo


# ---------- il registro ----------

import json  # noqa: E402
import os  # noqa: E402
import stat  # noqa: E402
from datetime import date, timedelta  # noqa: E402

from app.agent.loop import Traccia  # noqa: E402
from app.registro.scrittore import Registro  # noqa: E402
from tests.conftest import StubAgent, auth, parse_sse  # noqa: E402

CORPO = {"messages": [{"role": "user", "content": "scrivetemi a mario@esempio.it o al 333 123 4567"}]}


def _righe(registro: Registro) -> list[dict]:
    return registro.righe()


def test_un_turno_lascia_una_riga_senza_contatti(make_client, tmp_path):
    client = make_client(StubAgent([{"type": "token", "text": "Ecco."}, {"type": "done"}]))
    client.app.state.registro = registro = Registro(tmp_path, "pack-prova")
    eventi = parse_sse(client.post("/chat", json=CORPO, headers=auth()).text)
    turno = eventi[0]["turn_id"]

    (riga,) = _righe(registro)
    assert riga["tipo"] == "turno" and riga["turno"] == turno
    assert riga["esito"] == "risposta"
    assert riga["risposta"] == "Ecco."
    assert riga["citazioni"] == 0
    assert riga["domanda"] == "scrivetemi a [email] o al [telefono]"
    # Su disco, nemmeno un pezzo dei contatti.
    testo = next(registro.cartella.iterdir()).read_text(encoding="utf-8")
    assert "mario" not in testo and "4567" not in testo


def test_un_errore_lascia_una_riga_con_esito_errore(make_client, tmp_path):
    client = make_client(StubAgent([{"type": "error", "code": "x", "message": "giu'"}]))
    client.app.state.registro = registro = Registro(tmp_path, "pack-prova")
    client.post("/chat", json=CORPO, headers=auth())
    assert _righe(registro)[0]["esito"] == "errore"


def test_il_pollice_va_nello_stesso_file(make_client, tmp_path):
    client = make_client()
    client.app.state.registro = registro = Registro(tmp_path, "pack-prova")
    turno = parse_sse(client.post("/chat", json=CORPO, headers=auth()).text)[0]["turn_id"]
    client.post("/feedback", json={"turno": turno, "valore": "giu"}, headers=auth())
    righe = _righe(registro)
    assert [r["tipo"] for r in righe] == ["turno", "feedback"]
    assert righe[1]["turno"] == turno and righe[1]["valore"] == "giu"
    assert len(list(registro.cartella.iterdir())) == 1


def test_un_registro_che_non_scrive_non_ferma_il_turno(make_client, tmp_path):
    bloccata = tmp_path / "bloccata"
    bloccata.write_text("non sono una cartella", encoding="utf-8")
    client = make_client(StubAgent([{"type": "token", "text": "Ecco."}, {"type": "done"}]))
    client.app.state.registro = Registro(bloccata, "pack-prova")
    eventi = parse_sse(client.post("/chat", json=CORPO, headers=auth()).text)
    assert [e["type"] for e in eventi][-1] == "done"


def test_solo_il_servizio_legge_il_registro(tmp_path):
    registro = Registro(tmp_path, "pack-prova")
    registro.feedback("0" * 32, "su")
    file = next(registro.cartella.iterdir())
    assert stat.S_IMODE(os.stat(file).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(registro.cartella).st_mode) == 0o700


def test_i_giorni_oltre_la_conservazione_spariscono(tmp_path):
    registro = Registro(tmp_path, "pack-prova", giorni=90)
    registro.cartella.mkdir(parents=True)
    oggi = date(2026, 11, 22)
    vecchio = registro.cartella / f"{oggi - timedelta(days=91)}.jsonl"
    recente = registro.cartella / f"{oggi - timedelta(days=89)}.jsonl"
    estraneo = registro.cartella / "appunti.txt"
    for f in (vecchio, recente, estraneo):
        f.write_text("{}\n", encoding="utf-8")
    assert registro.pulisci(oggi) == [vecchio]
    assert recente.exists() and estraneo.exists()


def test_la_traccia_porta_lingua_e_ripiego():
    t = Traccia()
    assert t.lingua == "" and t.ripiego is False
    json.dumps({"tempi": t.tempi})


# ---------- le quote superate ----------

def test_la_quota_superata_lascia_una_riga_al_minuto_senza_testo(make_client, tmp_path):
    client = make_client(StubAgent([{"type": "token", "text": "Ecco."}, {"type": "done"}]))
    client.app.state.registro = registro = Registro(tmp_path, "pack-prova")
    codici = [client.post("/chat", json=CORPO, headers=auth()).status_code for _ in range(8)]
    assert codici.count(429) == 5   # quota di prova: 3 al minuto
    quote = [r for r in _righe(registro) if r["tipo"] == "quota"]
    assert len(quote) == 1
    assert set(quote[0]) == {"quando", "tipo", "installazione"}
    assert quote[0]["installazione"]


def test_un_minuto_dopo_la_quota_si_riscrive(tmp_path):
    registro = Registro(tmp_path, "pack-prova")
    registro.quota("sito")
    registro.quota("sito")
    registro.quota("altro sito")
    registro._quote["sito"] = "2000-01-01T00:00"   # come se fosse passato un minuto
    registro.quota("sito")
    assert [r["installazione"] for r in registro.righe() if r["tipo"] == "quota"] == ["sito", "altro sito", "sito"]
