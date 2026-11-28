"""Le sorgenti dal cruscotto: sources.json in un modulo, e la prova del sito."""
from __future__ import annotations

import json
import shutil
from urllib.parse import urlencode

import httpx
import pytest

from app.admin import sorgenti
from app.admin.sicurezza import hash_password
from app.config import settings
from app.sources.config import SourcesConfig
from tests.pacco import PACK

PASSWORD = "una-password-di-prova"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


@pytest.fixture
def cruscotto(tmp_path, make_client, monkeypatch):
    pack = tmp_path / "esempio"
    shutil.copytree(PACK, pack)
    monkeypatch.setenv("PACK_DIR", str(pack))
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


def _modulo(client, **cambi):
    campi = {**sorgenti.leggi(client.pack), "azione": "salva", **cambi}
    return client.post("/admin/sorgenti", content=urlencode(campi), headers=FORM, follow_redirects=False)


def _wordpress(richiesta: httpx.Request) -> httpx.Response:
    percorso = richiesta.url.path
    if percorso.endswith("/wp-json/wp/v2/types"):
        return httpx.Response(200, json={"post": {}, "page": {}})
    if percorso.endswith("/posts"):
        return httpx.Response(200, json=[{"id": 1}], headers={"x-wp-total": "42"})
    if percorso.endswith("/pages"):
        return httpx.Response(200, json=[{"id": 2}], headers={"x-wp-total": "7"})
    if percorso.endswith("/categories"):
        return httpx.Response(200, json=[{"name": "Storie &amp; racconti", "count": 3},
                                         {"name": "Prodotti", "count": 30}],
                              headers={"x-wp-totalpages": "1"})
    return httpx.Response(404)


def test_le_regole_di_natura_salvate_classificano_come_atteso(cruscotto):
    r = _modulo(cruscotto, site="https://www.apicoltori.test/",
                nature_by_category="Storie di apicoltori: testimonianza\nApi: mie: divulgativo",
                nature_by_title="numero \\d+ del notiziario: notiziario")
    assert r.status_code == 303
    config = SourcesConfig.load(cruscotto.pack / "sources.json")
    assert config.site == "https://www.apicoltori.test"
    assert config.nature_for("post", ["Storie di apicoltori"]) == ("testimonianza", True)
    assert config.nature_for("post", ["Api: mie"]) == ("divulgativo", True)  # si taglia all'ultimo «:»
    assert config.nature_for("post", [], "Numero 12 del notiziario")[0] == "notiziario"
    assert config.nature_for("page", [])[0] == "istituzionale"
    raw = json.loads((cruscotto.pack / "sources.json").read_text())
    assert raw["noise_selectors"] == ["script", "style", "nav", "form", "footer"]  # resta com'era


def test_una_natura_sbagliata_non_si_salva(cruscotto):
    prima = (cruscotto.pack / "sources.json").read_text()
    r = _modulo(cruscotto, nature_by_category="Prodotti: ricette", nature_by_title="(: notiziario")
    assert r.status_code == 200 and "non è una natura" in r.text and "espressione valida" in r.text
    assert "Prodotti: ricette" in r.text  # cio' che si era scritto resta nel modulo
    assert (cruscotto.pack / "sources.json").read_text() == prima


def test_i_commenti_dentro_le_mappe_restano(tmp_path):
    shutil.copytree(PACK, tmp_path / "p")
    file = tmp_path / "p" / "sources.json"
    raw = json.loads(file.read_text())
    raw["nature_by_category"]["//nota"] = "perche' Prodotti e' divulgativo"
    file.write_text(json.dumps(raw))
    sorgenti.salva(tmp_path / "p", {**sorgenti.leggi(tmp_path / "p")})
    assert json.loads(file.read_text())["nature_by_category"]["//nota"] == "perche' Prodotti e' divulgativo"


def test_la_prova_dice_quanti_contenuti_e_quali_categorie():
    with httpx.Client(transport=httpx.MockTransport(_wordpress)) as http:
        esito = sorgenti.prova("https://www.sito.it/", ["posts", "pages"], http)
    assert esito["totali"] == {"posts": 42, "pages": 7}
    assert esito["categorie"] == [("Prodotti", 30), ("Storie & racconti", 3)]


@pytest.mark.parametrize("risposta", [
    httpx.Response(404, text="<html>pagina non trovata</html>"),
    httpx.Response(200, text="<html>un sito qualunque</html>"),
])
def test_un_sito_che_non_e_wordpress_da_un_errore_leggibile(risposta):
    with httpx.Client(transport=httpx.MockTransport(lambda r: risposta)) as http:
        esito = sorgenti.prova("https://www.sito.it", ["posts"], http)
    assert "non come un sito WordPress" in esito["errore"]


def test_un_sito_che_non_risponde_da_un_errore_leggibile():
    def giu(richiesta):
        raise httpx.ConnectError("nessuno", request=richiesta)
    with httpx.Client(transport=httpx.MockTransport(giu)) as http:
        esito = sorgenti.prova("https://www.sito.it", ["posts"], http)
    assert "non raggiungibile" in esito["errore"]


def test_la_pagina_prova_senza_salvare(cruscotto, monkeypatch):
    monkeypatch.setattr(sorgenti, "prova", lambda sito, tipi: {
        "sito": sito, "totali": {"posts": 3}, "categorie": [("Prodotti", 2), ("Nuova", 1)]})
    prima = (cruscotto.pack / "sources.json").read_text()
    r = _modulo(cruscotto, azione="prova", site="https://altro.it")
    assert r.status_code == 200 and "risponde come un sito WordPress" in r.text
    assert "nessuna regola" in r.text  # «Nuova» non è nella mappa
    assert 'value="https://altro.it"' in r.text
    assert (cruscotto.pack / "sources.json").read_text() == prima


# ---------- i siti non WordPress (Fase 11b) ----------

def test_un_pack_wordpress_salvato_resta_com_era(cruscotto):
    prima = json.loads((cruscotto.pack / "sources.json").read_text())
    assert _modulo(cruscotto).status_code == 303
    dopo = json.loads((cruscotto.pack / "sources.json").read_text())
    assert dopo == prima and "origine" not in dopo


def test_si_salva_un_sito_da_sitemap_con_le_regole_per_percorso(cruscotto):
    r = _modulo(cruscotto, origine="sitemap", sitemap="https://www.apicoltori.test/sitemap.xml",
                nature_by_path="/storie/: testimonianza\n/chi-siamo: istituzionale", types="")
    assert r.status_code == 303
    c = SourcesConfig.load(cruscotto.pack / "sources.json")
    assert (c.origine, c.sitemap) == ("sitemap", "https://www.apicoltori.test/sitemap.xml")
    assert c.natura_della_pagina("/storie/anna/", "") == "testimonianza"
    assert c.types                                    # i tipi di prima restano, anche se il campo era vuoto
    t = cruscotto.get("/admin/sorgenti").text
    assert '<option value="sitemap" selected>' in t and "/storie/: testimonianza" in t


def test_si_salvano_i_percorsi_da_escludere(cruscotto):
    r = _modulo(cruscotto, origine="sitemap", sitemap="https://www.apicoltori.test/sitemap.xml",
                escludi_percorsi="/tag/\n\n/author/", types="")
    assert r.status_code == 303
    assert SourcesConfig.load(cruscotto.pack / "sources.json").escludi_percorsi == ("/tag/", "/author/")
    assert "/tag/\n/author/" in cruscotto.get("/admin/sorgenti").text
    r = _modulo(cruscotto, origine="sitemap", sitemap="https://www.apicoltori.test/sitemap.xml",
                escludi_percorsi="https://www.apicoltori.test/tag/", types="")
    assert r.status_code == 200 and "non è un percorso" in r.text


def test_si_salva_un_elenco_di_indirizzi(cruscotto):
    r = _modulo(cruscotto, origine="elenco", indirizzi="https://www.apicoltori.test/a/\n\nhttps://www.apicoltori.test/b/")
    assert r.status_code == 303
    assert SourcesConfig.load(cruscotto.pack / "sources.json").indirizzi == (
        "https://www.apicoltori.test/a/", "https://www.apicoltori.test/b/")


@pytest.mark.parametrize("cambi, frase", [
    ({"origine": "ftp"}, "l&#39;origine è una fra"),
    ({"origine": "sitemap", "sitemap": "sitemap.xml"}, "la sitemap si scrive intera"),
    ({"origine": "elenco", "indirizzi": ""}, "almeno un indirizzo"),
    ({"origine": "elenco", "indirizzi": "www.sito.it/a"}, "non è un indirizzo intero"),
    ({"nature_by_path": "/storie/: racconto"}, "non è una natura"),
    ({"nature_by_path": "/st(orie: testimonianza"}, "non è un&#39;espressione valida"),
])
def test_cio_che_non_si_salva(cruscotto, cambi, frase):
    prima = (cruscotto.pack / "sources.json").read_text()
    r = _modulo(cruscotto, **cambi)
    assert r.status_code == 200 and frase in r.text
    assert (cruscotto.pack / "sources.json").read_text() == prima


def _sito_qualunque(richiesta: httpx.Request) -> httpx.Response:
    p = richiesta.url.path
    if p == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /privato/\n")
    if p == "/sitemap.xml":
        return httpx.Response(200, text='<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                              '<url><loc>https://sito.test/privato/x/</loc></url>'
                              '<url><loc>https://sito.test/storie/anna/</loc></url>'
                              '<url><loc>https://sito.test/b/</loc></url></urlset>')
    if p == "/storie/anna/":
        return httpx.Response(200, text="<html><body><nav>Menu</nav><main><h1>Anna</h1><p>Il suo primo anno.</p></main></body></html>",
                              headers={"content-type": "text/html"})
    return httpx.Response(404)


def test_la_prova_di_un_sito_da_sitemap():
    pack = PACK
    esito = sorgenti.prova_pagine(pack, {"origine": "sitemap", "site": "https://sito.test",
                                         "sitemap": "https://sito.test/sitemap.xml",
                                         "nature_by_path": "/storie/: testimonianza"},
                                  http=httpx.Client(transport=httpx.MockTransport(_sito_qualunque)))
    assert esito["pagine"] == 3 and esito["saltate"] == ["https://sito.test/privato/x/: robots.txt non lo permette"]
    e = esito["esempio"]
    assert (e["titolo"], e["natura"]) == ("Anna", "testimonianza") and "Il suo primo anno." in e["testo"]
    assert esito["percorsi"] == [("/privato/", 1), ("/storie/", 1), ("/b/", 1)] and esito["esclusi"] == 0


def test_la_prova_conta_le_pagine_escluse():
    esito = sorgenti.prova_pagine(PACK, {"origine": "sitemap", "site": "https://sito.test",
                                         "sitemap": "https://sito.test/sitemap.xml",
                                         "escludi_percorsi": "/privato/\n/b/"},
                                  http=httpx.Client(transport=httpx.MockTransport(_sito_qualunque)))
    assert esito["pagine"] == 1 and esito["saltate"] == []
    assert esito["esclusi"] == 2 and dict(esito["percorsi_esclusi"]) == {"/privato/": 1, "/b/": 1}
    esito = sorgenti.prova_pagine(PACK, {"origine": "sitemap", "site": "https://sito.test",
                                         "sitemap": "https://sito.test/sitemap.xml",
                                         "escludi_percorsi": "/"},
                                  http=httpx.Client(transport=httpx.MockTransport(_sito_qualunque)))
    assert esito["errore"] == "Tutte le 3 pagine sono nei percorsi da escludere."


@pytest.mark.parametrize("campi, frase", [
    ({"origine": "sitemap", "sitemap": "https://sito.test/manca.xml"}, "risponde 404"),
    ({"origine": "elenco", "indirizzi": "https://sito.test/b/"}, "Nessuna delle prime pagine si legge"),
    ({"origine": "elenco", "indirizzi": ""}, "L'elenco è vuoto"),
])
def test_la_prova_che_non_va_lo_dice(campi, frase):
    esito = sorgenti.prova_pagine(PACK, {"site": "https://sito.test", **campi},
                                  http=httpx.Client(transport=httpx.MockTransport(_sito_qualunque)))
    assert frase in esito["errore"]


def test_la_pagina_mostra_la_prova_di_un_sito_qualunque(cruscotto, monkeypatch):
    monkeypatch.setattr(sorgenti, "prova_pagine", lambda pack, campi: {
        "origine": "sitemap", "pagine": 12, "saltate": [],
        "esempio": {"url": "https://sito.test/a/", "titolo": "A", "natura": "divulgativo", "parole": 5, "testo": "Testo pulito."}})
    t = _modulo(cruscotto, azione="prova", origine="sitemap", sitemap="https://sito.test/sitemap.xml").text
    assert "La sitemap elenca\n    <strong>12</strong> pagine" in t and "Testo pulito." in t
