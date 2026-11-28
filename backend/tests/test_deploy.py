"""I file del deploy e il controllo dell'installazione.

Docker non gira qui: l'immagine si prova sul VPS. Si controlla cio' che si
puo' leggere: che il compose non apra porte e monti la cartella dati, che
l'immagine non porti dentro segreti ne' pack, e che il controllo dica cosa
manca.
"""
from __future__ import annotations

import json
import shutil

import pytest
import yaml

from app import installazione
from app.admin.sicurezza import hash_password
from app.config import ROOT, prepara_cartella_dati, settings
from tests.pacco import PACK


# ---------- il compose e l'immagine ----------

@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text(encoding="utf-8"))


def test_ogni_servizio_ha_la_sua_cartella_dati_e_nessuna_porta(compose):
    servizi = compose["services"]
    assert "knobot-perlconsulting" in servizi
    cartelle = set()
    for nome, servizio in servizi.items():
        assert "ports" not in servizio, f"{nome} apre una porta sul VPS"
        assert servizio["networks"] == ["proxy"]
        assert servizio["restart"] == "unless-stopped"
        (volume,) = servizio["volumes"]
        cartella, dentro = volume.split(":")
        assert dentro == "/dati"
        cartelle.add(cartella)
    assert len(cartelle) == len(servizi)                  # una cartella per chatbot
    assert compose["networks"]["proxy"]["external"] is True


def test_l_immagine_non_porta_dentro_segreti_ne_pack():
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copie = [r.split()[1:] for r in docker.splitlines() if r.startswith("COPY") and "--from" not in r]
    copiati = {pezzo for riga in copie for pezzo in riga[:-1]}
    assert not copiati & {".env", "installations.json", "logs/", "packs/", "wiki/", "."}
    assert "KNOBOT_DATI=/dati" in docker and "USER knobot" in docker
    assert "--proxy-headers" in docker
    ignora = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for voce in (".env", "installations.json", "logs/", "packs/", ".git"):
        assert voce in ignora


def test_le_cartelle_dati_del_vps_non_vanno_nel_repository():
    assert "deploy/*/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


# ---------- il controllo ----------

@pytest.fixture
def dati(tmp_path, monkeypatch):
    for nome in ("PACK_DIR", "LOG_DIR", "INSTALLATIONS_FILE", "MODELLI_FILE", "MODELLO", "MODELLO_WIKI",
                 "ADMIN_UTENTE", "ADMIN_PASSWORD_HASH", "ADMIN_SEGRETO", "MISTRAL_API_KEY"):
        monkeypatch.delenv(nome, raising=False)
    cartella = tmp_path / "dati"
    monkeypatch.setenv("KNOBOT_DATI", str(cartella))
    settings.cache_clear()
    prepara_cartella_dati()
    yield cartella
    settings.cache_clear()


def _completa(dati, chiave="chiave-segretissima-xyz"):
    shutil.copytree(PACK, dati / "pack", dirs_exist_ok=True)
    (dati / "config" / ".env").write_text(
        f"ADMIN_UTENTE=roberto\nADMIN_PASSWORD_HASH={hash_password('una-password-di-prova')}\n"
        f"ADMIN_SEGRETO=s\nMODELLO=mistral\nMISTRAL_API_KEY={chiave}\n", encoding="utf-8")
    (dati / "config" / "installations.json").write_text(json.dumps({"installations": [
        {"token": "t", "name": "miosito.it", "origins": ["https://www.miosito.it"], "enabled": True}]}))


def _esegui(capsys, *argomenti):
    codice = installazione.main(["controlla", "--senza-modello", *argomenti])
    return codice, capsys.readouterr().out


def test_con_tutto_al_suo_posto_c_e_tutto_per_rispondere(dati, capsys):
    _completa(dati)
    codice, uscita = _esegui(capsys)
    assert codice == 0 and "C'è tutto per rispondere" in uscita
    assert "manca " not in uscita.replace("da fare", "")
    assert "chiave in MISTRAL_API_KEY" in uscita
    assert "chiave-segretissima-xyz" not in uscita             # il nome, mai il valore


def test_una_cartella_vuota_dice_cosa_manca(dati, capsys):
    codice, uscita = _esegui(capsys)
    assert codice == 1
    for cosa in ("l'accesso al cruscotto", "il pack", "il profilo del modello", "nessuna installazione"):
        assert cosa in uscita


def test_un_origine_senza_https_e_da_fare_non_blocca(dati, capsys):
    _completa(dati)
    (dati / "config" / "installations.json").write_text(json.dumps({"installations": [
        {"token": "t", "name": "miosito.it", "origins": ["http://www.miosito.it"], "enabled": True}]}))
    codice, uscita = _esegui(capsys)
    assert codice == 0 and "senza https" in uscita


def test_senza_widget_compilato_non_si_risponde(dati, capsys, monkeypatch, tmp_path):
    _completa(dati)
    monkeypatch.setenv("WIDGET_FILE", str(tmp_path / "non-c-e.js"))
    codice, uscita = _esegui(capsys)
    assert codice == 1 and "il widget non è compilato" in uscita


def test_il_modello_si_prova_se_non_si_dice_di_no(dati, capsys, monkeypatch):
    from app.admin import modello

    _completa(dati)

    async def giu(nome, client=None):
        return {"ok": False, "errore": "401"}

    monkeypatch.setattr(modello, "prova", giu)
    codice = installazione.main(["controlla"])
    assert codice == 1 and "il modello non risponde: 401" in capsys.readouterr().out
