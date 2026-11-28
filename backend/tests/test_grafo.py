"""Il grafo della wiki e la pagina letta dal cruscotto."""
from __future__ import annotations

import shutil

import pytest

from app.admin import grafo
from app.admin.sicurezza import hash_password
from app.config import settings
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def pack(tmp_path):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    varroa = pack / "wiki" / "pages" / "varroa.md"
    # Un rimando a una voce della mappa non ancora scritta, uno verso il nulla,
    # e un link al sito con un carattere da non lasciare passare.
    varroa.write_text(varroa.read_text().replace(
        "[[calendario-apistico]]",
        "[[calendario-apistico]], [[api-regine]], [[non-esiste]]\n\n"
        "Vedi [<b>il sito</b>](https://www.esempio.it/varroa/?a=1&b=2).",
    ))
    mappa = pack / "wiki" / "MAPPA.md"
    mappa.write_text(mappa.read_text() + "- api-regine | concetto | Le api regine | Da scrivere\n")
    return pack


@pytest.fixture
def cruscotto(pack, tmp_path, make_client, monkeypatch):
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    client.post("/admin/accesso", content=f"utente=roberto&password={PASSWORD}",
                headers=FORM, follow_redirects=False)
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def test_nodi_e_archi_vengono_dall_indice(cruscotto):
    d = cruscotto.get("/admin/conoscenza/grafo.json").json()
    indice = cruscotto.app.state.indice
    nodi = {n["id"]: n for n in d["nodi"]}
    assert {s for s, n in nodi.items() if not n["mancante"]} == set(indice.pagine)
    archi = {tuple(a) for a in d["archi"]}
    assert ("varroa", "calendario-apistico") in archi and ("calendario-apistico", "varroa") in archi
    # La voce della mappa non scritta e' un nodo vuoto, raggiunto da un arco.
    assert nodi["api-regine"]["mancante"] is True and ("varroa", "api-regine") in archi
    # Un rimando verso il nulla non e' un arco, e non e' un nodo.
    assert "non-esiste" not in nodi and not any("non-esiste" in a for a in archi)
    assert nodi["varroa"]["famiglia"] in d["famiglie"]
    assert nodi["varroa"]["rimandi"] == sum("varroa" in a for a in archi)


def test_la_pagina_mostra_le_sezioni_e_chi_la_cita(cruscotto):
    r = cruscotto.get("/admin/conoscenza/pagina/varroa")
    assert r.status_code == 200
    t = r.text
    assert "<h1>Varroa</h1>" in t and "<h2>Collegate</h2>" in t
    assert 'href="/admin/conoscenza/pagina/calendario-apistico"' in t
    # Chi rimanda a varroa: il calendario.
    citano = t[t.index("La citano"):]
    assert 'href="/admin/conoscenza/pagina/calendario-apistico"' in citano
    # Una voce non ancora scritta non e' un link, e l'HTML del testo non passa.
    assert 'title="non è ancora una pagina">api-regine' in t
    assert "<b>il sito</b>" not in t and "&lt;b&gt;il sito&lt;/b&gt;" in t
    assert 'href="https://www.esempio.it/varroa/?a=1&amp;b=2"' in t
    assert 'href="/admin/conoscenza/grafo?centro=varroa"' in t


def test_una_pagina_che_non_c_e(cruscotto):
    assert cruscotto.get("/admin/conoscenza/pagina/non-esiste").status_code == 404


def test_il_grafo_ha_la_sua_pagina_e_il_suo_link(cruscotto):
    r = cruscotto.get("/admin/conoscenza/grafo?centro=varroa")
    assert r.status_code == 200 and '"varroa"' in r.text and "<canvas" in r.text
    assert 'href="/admin/conoscenza/grafo"' in cruscotto.get("/admin/conoscenza").text


@pytest.mark.parametrize("url", ["/admin/conoscenza/grafo", "/admin/conoscenza/grafo.json",
                                 "/admin/conoscenza/pagina/varroa"])
def test_vogliono_la_sessione(pack, make_client, monkeypatch, url):
    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", "segreto-di-prova")
    settings.cache_clear()
    client = make_client()
    try:
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/admin/accesso"
    finally:
        client.__exit__(None, None, None)
        settings.cache_clear()


def test_in_html_elenchi_e_paragrafi():
    html = str(grafo.in_html("Una **riga**\nche continua.\n\n- uno [[a]]\n- due [[b]]", {"a": "La pagina A"}))
    assert html.startswith("<p>Una <strong>riga</strong> che continua.</p>")
    assert '<li>uno <a href="/admin/conoscenza/pagina/a">La pagina A</a></li>' in html
    assert '<span class="rimando-mancante"' in html
