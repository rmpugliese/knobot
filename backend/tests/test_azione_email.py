"""Lo strumento email della piattaforma: la dichiarazione (Fase 11, gruppo 1)."""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

import pytest

from app.azioni import campi as C
from app.azioni import email as E
from app.mcpclient.registry import AzioneEmail, Registro
from app.pack import forma
from tests.pacco import PACK

VOCE = {
    "name": "posta",
    "tipo": "email",
    "destinatario": "info@esempio.test",
    "oggetto_prefisso": "[chatbot]",
    "informativa": "I dati servono solo a risponderti.",
    "campi": [
        {"nome": "telefono", "etichetta": "Telefono", "tipo": "telefono"},
        {"nome": "argomento", "etichetta": "Argomento", "tipo": "scelta",
         "opzioni": ["soci", "altro"], "obbligatorio": True, "dal_modello": True},
    ],
    "tools": {"scrivi": {"etichetta": "Preparo il messaggio",
                         "quando": ["chi vuole scrivere a chi gestisce il sito"]}},
}


def test_i_campi_sono_i_minimi_poi_quelli_del_pack_poi_il_consenso():
    nomi = [c.nome for c in C.schema(VOCE["campi"])]
    assert nomi == ["nome", "email", "oggetto", "messaggio", "telefono", "argomento", "consenso"]
    assert all(c.minimo for c in C.schema([]))


def test_un_campo_del_pack_non_toglie_ne_rifa_un_minimo():
    schema = C.schema([{"nome": "email", "etichetta": "Altra"}])
    assert [c.etichetta for c in schema if c.nome == "email"] == ["La tua email, per risponderti"]
    assert any("c'è già" in p for p in C.problemi([{"nome": "email"}]))


@pytest.mark.parametrize("campi, parola", [
    ([{"etichetta": "senza nome"}], "manca il nome"),
    ([{"nome": "a"}, {"nome": "a"}], "ripetuto"),
    ([{"nome": "a", "tipo": "colore"}], "non esiste"),
    ([{"nome": "a", "tipo": "scelta"}], "opzioni"),
])
def test_i_campi_sbagliati_si_segnalano(campi, parola):
    assert any(parola in p for p in C.problemi(campi))


def test_il_modello_vede_solo_i_campi_che_puo_proporre():
    parametri = E.parametri(VOCE)["properties"]
    assert set(parametri) == {"oggetto", "messaggio", "argomento"}
    assert "destinatario" not in json.dumps(E.parametri(VOCE))


def _registro(tmp_path: Path, voce: dict) -> Registro:
    file = tmp_path / "mcp_servers.json"
    file.write_text(json.dumps({"servers": [voce]}), encoding="utf-8")
    r = Registro(file)
    r.carica()
    asyncio.run(r.leggi_strumenti())
    return r


def test_nel_registro_e_uno_strumento_come_gli_altri(tmp_path):
    r = _registro(tmp_path, VOCE)
    assert r.schemi_visibili(None) == ["posta__scrivi"]
    assert r.etichetta_di("posta__scrivi") == "Preparo il messaggio"
    assert r.scheda_di("posta__scrivi").quando == ("chi vuole scrivere a chi gestisce il sito",)
    azione = r.azione_di("posta__scrivi")
    assert isinstance(azione, AzioneEmail) and azione.destinatario == "info@esempio.test"
    assert r.salute()["server"][0]["trasporto"] == "piattaforma"
    assert not r.errori
    with pytest.raises(RuntimeError):
        asyncio.run(r.chiama("posta__scrivi", {}))


def test_negata_o_spenta_non_si_vede(tmp_path):
    negata = {**VOCE, "tools": {"scrivi": {**VOCE["tools"]["scrivi"], "negato": "non ora"}}}
    assert _registro(tmp_path, negata).schemi_visibili(None) == []
    assert _registro(tmp_path, {**VOCE, "enabled": False}).schemi_visibili(None) == []


@pytest.fixture
def copia(tmp_path) -> Path:
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    return pack


def _con(pack: Path, voce: dict) -> None:
    file = pack / "mcp_servers.json"
    raw = json.loads(file.read_text())
    raw["servers"].append(voce)
    file.write_text(json.dumps(raw, ensure_ascii=False))


def test_il_controllo_del_pack_accetta_un_email_ben_fatta(copia):
    _con(copia, VOCE)
    assert forma(copia) == []


@pytest.mark.parametrize("cambio, parola", [
    ({"destinatario": "non-un-indirizzo"}, "destinatario"),
    ({"informativa": " "}, "informativa"),
    ({"tools": {"scrivi": {"quando": []}}}, "quando"),
    ({"campi": [{"nome": "messaggio"}]}, "c'è già"),
])
def test_il_controllo_del_pack_segnala_cosa_manca(copia, cambio, parola):
    _con(copia, {**VOCE, **cambio})
    assert any(parola in p for p in forma(copia))
