"""Una wiki da zero dal cruscotto: i passi in fila, e la mappa corretta
nella pagina prima di distillare."""
from __future__ import annotations

import asyncio
import os
import shutil
import time
from urllib.parse import urlencode

import pytest

from app.admin import conoscenza as C
from app.admin.sicurezza import hash_password
from app.config import settings
from app.wiki.config import WikiConfig
from app.wiki.mapping import leggi_mappa
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                headers=FORM, follow_redirects=False)
    client.pack = pack
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _finito(lavori: C.Lavori, id: str, esito: str, quando: float) -> None:
    file = lavori.cartella / f"{id}.txt"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"2026-11-25 10:00 UTC · {esito}\nuscita\n")
    os.utime(file, (quando, quando))


def test_i_passi_sono_in_fila(cruscotto):
    pagina = cruscotto.get("/admin/conoscenza").text
    titoli = [C.lavoro(id).titolo for id in C.DA_ZERO]
    assert titoli[0] == "Stima del tempo" and titoli[-1] == "Lint" and len(titoli) == 10
    posizioni = [pagina.index(f'id="passo-{id}"') for id in C.DA_ZERO]
    assert posizioni == sorted(posizioni)


def test_la_distillazione_e_rifiutata_prima_della_revisione(cruscotto):
    r = cruscotto.post("/admin/conoscenza/lavoro/zero-distilla")
    assert r.status_code == 409 and "revisione della mappa" in r.json()["detail"]
    assert 'data-lavoro="zero-distilla" data-titolo' in cruscotto.get("/admin/conoscenza").text


def test_revisionata_solo_se_salvata_dopo_la_revisione(tmp_path):
    lavori = C.Lavori(tmp_path)
    ora = time.time()
    assert not lavori.revisionata()
    _finito(lavori, "zero-mappa", "riuscito", ora - 30)
    _finito(lavori, "zero-revisione", "riuscito", ora - 20)
    assert not lavori.revisionata()          # rivista ma non salvata
    lavori.mappa_salvata()
    assert lavori.revisionata()
    _finito(lavori, "zero-mappa", "riuscito", ora + 10)
    assert not lavori.revisionata()          # una mappa nuova va rivista
    _finito(lavori, "zero-revisione", "finito con errori", ora + 20)
    assert not lavori.revisionata()


def test_la_mappa_corretta_nella_pagina_e_quella_che_la_distillazione_legge(cruscotto):
    file = cruscotto.pack / "wiki" / "MAPPA.md"
    testo = file.read_text().replace("- varroa | concetto | Varroa | Varroa\n", "") \
        + "\n## concetto\n\n- nutrizione-invernale | concetto | Nutrizione invernale | Cosa dare alle api d'inverno\n"
    r = cruscotto.post("/admin/conoscenza/mappa", content=urlencode({"testo": testo}),
                       headers=FORM, follow_redirects=False)
    assert r.status_code == 303
    wiki = WikiConfig.load(cruscotto.pack / "pack.json")
    slug = {v.slug for v in leggi_mappa(wiki, set(wiki.types))}
    assert "nutrizione-invernale" in slug and "varroa" not in slug


def test_una_mappa_senza_voci_non_si_salva(cruscotto):
    file = cruscotto.pack / "wiki" / "MAPPA.md"
    prima = file.read_text()
    r = cruscotto.post("/admin/conoscenza/mappa", content=urlencode({"testo": "- solo | tipo-inventato | x | y"}),
                       headers=FORM)
    assert r.status_code == 200 and "nessuna voce" in r.text and "tipo non ammesso" in r.text
    assert file.read_text() == prima


def test_dopo_la_revisione_e_il_salvataggio_la_distillazione_parte(cruscotto, monkeypatch):
    cruscotto.get("/admin/conoscenza")  # crea i lavori del pack
    lavori = cruscotto.app.state.lavori
    _finito(lavori, "zero-revisione", "riuscito", time.time() - 5)
    file = cruscotto.pack / "wiki" / "MAPPA.md"
    cruscotto.post("/admin/conoscenza/mappa", content=urlencode({"testo": file.read_text()}), headers=FORM)
    lanciati = []

    async def avvia(argomenti, ambiente):
        lanciati.append(argomenti)
        return await asyncio.create_subprocess_exec(
            "true", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)

    monkeypatch.setattr(C.Lavori, "_avvia", staticmethod(avvia))
    r = cruscotto.post("/admin/conoscenza/lavoro/zero-distilla")
    assert r.status_code == 200
    assert lanciati == [("-m", "backend.app.wiki", "ingest", "--no-approva")]
    # Si aspetta la fine: un processo lasciato a meta' viene raccolto piu'
    # tardi, nel mezzo di un altro test, e Python 3.11.5 puo' sbagliare un
    # ast.parse che sta girando in quel momento.
    fine = time.time() + 10
    while lavori.occupato and time.time() < fine:
        time.sleep(0.05)
    assert not lavori.occupato


def test_un_lavoro_con_un_seguito_lo_lancia_solo_se_il_primo_riesce(tmp_path, monkeypatch):
    due = C.Lavoro("due", "Due", "", ("-c", "print('primo')"), poi=("-c", "print('secondo')"))
    rotto = C.Lavoro("rotto", "Rotto", "", ("-c", "import sys; sys.exit(1)"), poi=("-c", "print('mai')"))
    monkeypatch.setattr(C, "LAVORI", {"due": due, "rotto": rotto})

    async def giro(id):
        lavori = C.Lavori(tmp_path)
        await lavori.lancia(id, dict(os.environ))
        return [e async for e in lavori.segui()]

    righe = [e["testo"] for e in asyncio.run(giro("due")) if e["type"] == "riga"]
    assert righe[0] == "primo" and righe[-1] == "secondo"
    eventi = asyncio.run(giro("rotto"))
    assert "mai" not in [e.get("testo") for e in eventi] and eventi[-1]["esito"] == "finito con errori"
