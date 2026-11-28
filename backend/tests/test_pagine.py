"""Le sorgenti da un sito che non e' WordPress: sitemap, elenco, robots."""
from __future__ import annotations

import json

import httpx
import pytest

from app.sources import pagine as G
from app.sources.config import SourcesConfig
from app.sources.store import SourceStore

SITO = "https://sito.test"


def _html(titolo, testo, extra=""):
    return (f"<html><head><title>{titolo} | Il sito</title></head><body>"
            f"<nav>Menu Home Chi siamo Contatti</nav><main><h1>{titolo}</h1><p>{testo}</p>{extra}</main>"
            f"<footer>Tutti i diritti riservati</footer></body></html>")


PAGINE = {
    "/chi-siamo/": _html("Chi siamo", "Siamo un'associazione nata nel 2019."),
    "/storie/anna/": _html("La storia di Anna", "Anna racconta il suo primo anno."),
    "/servizi.html": _html("Servizi", "Corsi, prestiti di attrezzatura e visite."),
    "/privato/bozza/": _html("Bozza", "Da non leggere."),
    "/en/about/": _html("About", "In English."),
    "/vuota/": "<html><body><main></main></body></html>",
}
INDICE = f"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>{SITO}/sitemap-pagine.xml</loc></sitemap>
  <sitemap><loc>{SITO}/sitemap-storie.xml</loc></sitemap>
</sitemapindex>"""


def _mappa(*voci):
    righe = "".join(f"<url><loc>{SITO}{p}</loc>{f'<lastmod>{d}</lastmod>' if d else ''}</url>" for p, d in voci)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{righe}</urlset>'


def _trasporto(chiesti: list[str], mappe: dict[str, str] | None = None):
    mappe = mappe or {
        "/sitemap.xml": INDICE,
        "/sitemap-pagine.xml": _mappa(("/chi-siamo/", "2026-10-01"), ("/servizi.html", ""), ("/privato/bozza/", ""),
                                      ("/en/about/", ""), ("/vuota/", ""), ("/sparita/", "")),
        "/sitemap-storie.xml": _mappa(("/storie/anna/", "2026-09-15"), ("/chi-siamo/", "2026-10-01")),
    }

    def risposta(req: httpx.Request) -> httpx.Response:
        chiesti.append(req.url.path)
        assert req.headers["user-agent"] == G.AGENTE
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /privato/\n")
        if req.url.path in mappe:
            return httpx.Response(200, text=mappe[req.url.path], headers={"content-type": "application/xml"})
        if req.url.path in PAGINE:
            return httpx.Response(200, text=PAGINE[req.url.path],
                                  headers={"content-type": "text/html; charset=utf-8",
                                           "last-modified": "Tue, 03 Nov 2026 08:00:00 GMT"})
        return httpx.Response(404, text="non c'è")
    return httpx.MockTransport(risposta)


@pytest.fixture
def config(tmp_path):
    def fai(**altro):
        raw = {"site": SITO, "output_dir": str(tmp_path / "sources"), "origine": "sitemap",
               "sitemap": f"{SITO}/sitemap.xml", "noise_selectors": ["nav", "footer"],
               "nature_by_path": {"/storie/": "testimonianza", "/chi-siamo": "istituzionale"},
               "default_nature": "divulgativo", **altro}
        f = tmp_path / "sources.json"
        f.write_text(json.dumps(raw))
        return SourcesConfig.load(f)
    return fai


def _lettore(config, chiesti, pause=None, mappe=None):
    client = httpx.Client(transport=_trasporto(chiesti, mappe), headers={"User-Agent": G.AGENTE})
    return G.Lettore(config, client=client, dormi=(pause.append if pause is not None else lambda s: None))


def _sorgenti(config):
    return {d["slug"]: d for _, d in SourceStore(config.output_dir).all_frontmatter()}


def test_dalla_sitemap_le_pagine_pulite_con_la_loro_natura(config):
    c = config()
    chiesti, pause = [], []
    store = SourceStore(c.output_dir)
    report = G.sync_pagine(c, store, _lettore(c, chiesti, pause), oggi="2026-11-26")
    assert sorted(report.aggiunti) == ["anna", "chi-siamo", "servizi"]
    saltati = dict(report.saltati)
    assert saltati["bozza"] == "robots.txt non lo permette"
    assert saltati["vuota"] == "nessun contenuto testuale" and saltati["sparita"] == "risponde 404"
    assert "about" not in saltati and "/en/about/" not in chiesti          # un'altra lingua non si chiede
    s = _sorgenti(c)
    assert s["chi-siamo"]["url"] == f"{SITO}/chi-siamo/" and s["chi-siamo"]["titolo"] == "Chi siamo"
    assert s["chi-siamo"]["natura"] == "istituzionale" and s["anna"]["natura"] == "testimonianza"
    assert s["servizi"]["natura"] == "divulgativo" and s["servizi"]["modificato"] == "2026-11-03"   # da Last-Modified
    assert s["anna"]["modificato"] == "2026-09-15" and s["chi-siamo"]["id"] >= G.BASE_ID           # dalla sitemap
    corpo = store.body(store.dir / "chi-siamo.md")
    assert "Siamo un'associazione" in corpo and "Menu" not in corpo and "diritti riservati" not in corpo
    assert "## Chi siamo" not in corpo                                       # il titolo non si ripete
    assert chiesti.count("/chi-siamo/") == 1                                 # in due sitemap, letta una volta
    assert chiesti.count("/robots.txt") == 1 and pause and all(p <= c.pausa for p in pause)


def test_al_secondo_giro_una_pagina_con_la_stessa_data_non_si_riscarica(config):
    c = config()
    store = SourceStore(c.output_dir)
    G.sync_pagine(c, store, _lettore(c, []), oggi="2026-11-26")
    chiesti = []
    report = G.sync_pagine(c, store, _lettore(c, chiesti), oggi="2026-11-26")
    assert "/chi-siamo/" not in chiesti and "/storie/anna/" not in chiesti   # date nella sitemap
    assert "/servizi.html" in chiesti and "servizi" in report.invariati      # senza data: si guarda
    assert report.aggiunti == [] and report.aggiornati == []


def test_il_prune_toglie_le_pagine_sparite_dalla_sitemap(config):
    c = config()
    store = SourceStore(c.output_dir)
    G.sync_pagine(c, store, _lettore(c, []), oggi="2026-11-26")
    mappe = {"/sitemap.xml": _mappa(("/chi-siamo/", "2026-10-01"))}
    report = G.sync_pagine(c, store, _lettore(c, [], mappe=mappe), prune=True)
    assert sorted(report.rimossi) == ["anna.md", "servizi.md"] and set(_sorgenti(c)) == {"chi-siamo"}


def test_i_percorsi_esclusi_non_si_chiedono_e_al_prune_se_ne_vanno(config):
    c = config()
    store = SourceStore(c.output_dir)
    G.sync_pagine(c, store, _lettore(c, []), oggi="2026-11-26")
    c = config(escludi_percorsi=["/storie/", "servizi.html"])
    assert c.escluso(f"{SITO}/storie/anna/") and c.escluso(f"{SITO}/servizi.html")
    assert not c.escluso(f"{SITO}/chi-siamo/") and not c.escluso(f"{SITO}/altro/storie/")
    chiesti = []
    report = G.sync_pagine(c, store, _lettore(c, chiesti), oggi="2026-11-26", prune=True)
    assert "/storie/anna/" not in chiesti and "/servizi.html" not in chiesti
    assert sorted(report.rimossi) == ["anna.md", "servizi.md"] and set(_sorgenti(c)) == {"chi-siamo"}


def test_da_un_elenco_di_indirizzi(config):
    c = config(origine="elenco", indirizzi=[f"{SITO}/servizi.html", f"{SITO}/servizi.html", f"{SITO}/storie/anna/"])
    chiesti = []
    report = G.sync_pagine(c, SourceStore(c.output_dir), _lettore(c, chiesti), oggi="2026-11-26")
    assert sorted(report.aggiunti) == ["anna", "servizi"] and "/sitemap.xml" not in chiesti
    assert chiesti.count("/servizi.html") == 1


@pytest.mark.parametrize("altro, frase", [
    ({"sitemap": ""}, "manca l'indirizzo della sitemap"),
    ({"sitemap": f"{SITO}/non-ce.xml"}, "risponde 404"),
    ({"sitemap": f"{SITO}/chi-siamo/"}, "non è una sitemap XML"),
])
def test_una_sitemap_che_non_va_lo_dice(config, altro, frase):
    from app.sources.wordpress import SourceError

    c = config(**altro)
    with pytest.raises(SourceError, match=frase):
        G.sync_pagine(c, SourceStore(c.output_dir), _lettore(c, []))


def test_le_sorgenti_delle_pagine_non_toccano_quelle_dei_documenti(config):
    c = config()
    store = SourceStore(c.output_dir)
    store.dir.mkdir(parents=True)
    (store.dir / "guida-p1.md").write_text(
        '---\nid: 1000000000001\ntipo: documento\nslug: guida-p1\nurl: https://x.test/g.pdf#page=1\n'
        'titolo: "G"\npubblicato: 2026-11-26\nmodificato: 2026-11-26\ncategorie: []\nnatura: divulgativo\n'
        'parole: 3\ndocumento: "g.pdf"\npagine: "1-2"\n---\n\n# G\n\ntesto\n')
    G.sync_pagine(c, store, _lettore(c, []), prune=True, oggi="2026-11-26")
    assert "guida-p1" in _sorgenti(c)


def test_il_comando_sync_sceglie_l_origine(config, monkeypatch, capsys):
    from app.sources import cli

    c = config(origine="elenco", indirizzi=[f"{SITO}/chi-siamo/"])
    vero = G.Lettore
    monkeypatch.setattr(G, "Lettore", lambda cfg: vero(cfg, client=httpx.Client(transport=_trasporto([])),
                                                         dormi=lambda s: None))
    assert cli.main(["--config", str(c.output_dir.parent / "sources.json"), "sync"]) == 0
    assert "aggiunto    chi-siamo" in capsys.readouterr().out and "chi-siamo" in _sorgenti(c)
