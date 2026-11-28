"""Una distillazione interrotta dal servizio del modello si riprende: le
sorgenti fallite cosi' non si segnano come fatte."""
from __future__ import annotations

import json
import shutil

import pytest

from app.config import settings
from app.llm.client import LLMProtocolError, LLMTimeout, LLMUnavailable
from app.wiki import cli
from app.wiki.ingest import STATO
from tests.pacco import PACK


@pytest.fixture
def pack(tmp_path, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    settings.cache_clear()
    monkeypatch.setattr(cli, "_preflight", lambda: True)
    yield pack
    settings.cache_clear()


def _distilla(pack, completa, monkeypatch, capsys) -> str:
    monkeypatch.setattr(cli, "completa", completa)
    cli.main(["--config", str(pack / "pack.json"), "--sources", str(pack / "sources.json"),
              "ingest", "--no-approva", "--limite", "3"])
    return capsys.readouterr().out


def _fatte(pack) -> set[str]:
    stato = pack / "wiki" / STATO
    return set(json.loads(stato.read_text())["fatte"]) if stato.exists() else set()


def test_un_servizio_giu_non_segna_le_sorgenti_e_il_lancio_dopo_le_riprende(pack, monkeypatch, capsys):
    def giu(sistema, utente):
        raise LLMProtocolError("Il modello ha risposto 502: All backends failed", status=502)

    uscita = _distilla(pack, giu, monkeypatch, capsys)
    assert "3 sorgenti da distillare (0 gia' fatte)" in uscita
    assert "3 sorgenti non distillate perche' il servizio del modello non ha risposto" in uscita
    assert _fatte(pack) == set()
    assert "si riprende al prossimo lancio" in (pack / "wiki" / "log.md").read_text()

    uscita = _distilla(pack, lambda s, u: "NESSUNA", monkeypatch, capsys)
    assert "3 sorgenti da distillare (0 gia' fatte)" in uscita
    assert len(_fatte(pack)) == 3 and "non distillate" not in uscita


def test_un_errore_della_richiesta_segna_la_sorgente(pack, monkeypatch, capsys):
    def rifiuta(sistema, utente):
        raise LLMProtocolError("Il modello ha risposto 400: troppo lunga", status=400)

    uscita = _distilla(pack, rifiuta, monkeypatch, capsys)
    assert len(_fatte(pack)) == 3 and "non distillate" not in uscita


def test_il_servizio_che_cade_al_secondo_tentativo(pack, monkeypatch, capsys):
    risposte = iter(["NESSUNA", LLMTimeout("in ritardo")] * 3)

    def una_e_poi_giu(sistema, utente):
        r = next(risposte)
        if isinstance(r, Exception):
            raise r
        return r

    _distilla(pack, una_e_poi_giu, monkeypatch, capsys)
    assert _fatte(pack) == set()


@pytest.mark.parametrize("errore, passeggero", [
    (LLMUnavailable("giu"), True),
    (LLMTimeout("lento"), True),
    (LLMProtocolError("x", status=502), True),
    (LLMProtocolError("x", status=429), True),
    (LLMProtocolError("x", status=400), False),
    (LLMProtocolError("x"), False),
])
def test_quali_errori_sono_passeggeri(errore, passeggero):
    assert errore.passeggero is passeggero
