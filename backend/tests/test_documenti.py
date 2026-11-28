"""I documenti PDF del pack e le loro sorgenti."""
from __future__ import annotations

import shutil

import pytest

from app.config import settings
from app.sources import documenti as D
from app.sources.config import SourcesConfig
from app.sources.store import SourceStore
from tests.pacco import PACK
from tests.pdf_finto import pdf

BACKEND = "https://chat.esempio.it"
GUIDA = pdf([["Introduzione", "Una guida per chi comincia."], ["Continua l'introduzione."],
             ["La varroa", "Si cura in autunno."], ["Ancora sulla varroa."]],
            [("Introduzione", 1), ("La varroa", 3)], titolo="Guida per cominciare")


@pytest.fixture
def pack(tmp_path):
    p = tmp_path / "esempio"
    shutil.copytree(PACK, p)
    return p


def _store(pack):
    return SourceStore(SourcesConfig.load(pack / "sources.json").output_dir)


def _dei_documenti(pack):
    return sorted((d for _, d in _store(pack).all_frontmatter() if d.get("tipo") == "documento"),
                  key=lambda d: d["slug"])


def test_ogni_capitolo_e_una_sorgente_che_cita_la_sua_pagina(pack):
    e = D.aggiungi(pack, "Guida Àpi 2026.PDF", GUIDA, diritti="Pubblicata dall'autore con licenza CC BY", backend=BACKEND)
    assert (e.file, e.titolo, e.pagine, e.capitoli, e.invariato) == ("guida-api-2026.pdf", "Guida per cominciare", 4, 2, False)
    assert (pack / "documenti" / "guida-api-2026.pdf").read_bytes() == GUIDA
    a, b = _dei_documenti(pack)
    assert a["slug"] == "guida-api-2026-p1" and a["pagine"] == "1-2"
    assert a["url"] == f"{BACKEND}/documenti/guida-api-2026.pdf#page=1"
    assert b["url"].endswith("#page=3") and b["titolo"] == "Guida per cominciare — La varroa"
    assert a["documento"] == "guida-api-2026.pdf" and a["diritti"].startswith("Pubblicata")
    assert a["natura"] == "divulgativo" and a["id"] >= D.BASE_ID
    corpo = _store(pack).body(next(p for p, d in _store(pack).all_frontmatter() if d.get("slug") == "guida-api-2026-p3"))
    assert "Si cura in autunno." in corpo and "Una guida" not in corpo
    (voce,) = D.elenco(pack)
    assert voce["impronta"] and voce["capitoli"] == 2 and voce["diritti"]
    assert "guida-api-2026-p1" in (_store(pack).dir / "INDEX.md").read_text()


def test_lo_stesso_contenuto_non_cambia_niente_e_uno_nuovo_riscrive(pack):
    D.aggiungi(pack, "guida.pdf", GUIDA, backend=BACKEND)
    ids = [d["id"] for d in _dei_documenti(pack)]
    assert D.aggiungi(pack, "guida.pdf", GUIDA, backend=BACKEND).invariato
    nuova = pdf([["Tutto in una pagina sola, con testo a sufficienza per contare."]], titolo="Guida per cominciare")
    e = D.aggiungi(pack, "guida.pdf", nuova, backend=BACKEND)
    assert not e.invariato and e.capitoli == 1
    (sola,) = _dei_documenti(pack)
    assert sola["id"] == ids[0]                       # stessa prima pagina, stesso id
    assert len(D.elenco(pack)) == 1


def test_un_pdf_online_si_cita_al_suo_indirizzo(pack):
    D.aggiungi(pack, "g.pdf", GUIDA, indirizzo_pubblico="https://www.apicoltori.test/wp-content/g.pdf#page=9")
    assert _dei_documenti(pack)[0]["url"] == "https://www.apicoltori.test/wp-content/g.pdf#page=1"


@pytest.mark.parametrize("dati, altro, messaggio", [
    (pdf([[], [], ["poco"]]), {"backend": BACKEND}, "fatto di immagini"),
    (GUIDA, {}, "Serve un indirizzo da citare"),
])
def test_cio_che_non_si_importa_lo_dice_e_non_scrive(pack, dati, altro, messaggio):
    with pytest.raises(D.NonImportabile, match=messaggio):
        D.aggiungi(pack, "x.pdf", dati, **altro)
    assert D.elenco(pack) == [] and not (pack / "documenti").exists() and _dei_documenti(pack) == []


def test_troppo_grande(pack, monkeypatch):
    monkeypatch.setattr(D, "DIMENSIONE_MAX", 100)
    with pytest.raises(D.NonImportabile, match="troppo grande"):
        D.aggiungi(pack, "x.pdf", GUIDA, backend=BACKEND)


def test_togliere_un_documento_toglie_le_sue_sorgenti_e_il_prune_non_le_tocca(pack):
    D.aggiungi(pack, "a.pdf", GUIDA, backend=BACKEND)
    D.aggiungi(pack, "b.pdf", GUIDA, backend=BACKEND)
    store = _store(pack)
    articoli = [p.name for p, d in store.all_frontmatter() if d.get("tipo") != "documento"]
    # Il prune di WordPress con nessun articolo vivo toglie gli articoli, non i documenti.
    tolti = store.prune(set(), dry_run=True)
    assert sorted(tolti) == sorted(articoli) and not any(n.startswith(("a-p", "b-p")) for n in tolti)
    assert D.togli(pack, "a.pdf") == 2
    assert [d["documento"] for d in _dei_documenti(pack)] == ["b.pdf", "b.pdf"]
    assert not (pack / "documenti" / "a.pdf").exists() and [d["file"] for d in D.elenco(pack)] == ["b.pdf"]
    with pytest.raises(KeyError):
        D.togli(pack, "a.pdf")


@pytest.mark.parametrize("nome, atteso", [
    ("Guida Àpi 2026.PDF", "guida-api-2026.pdf"), ("../../etc/passwd", "passwd.pdf"),
    ("", "documento.pdf"), ("già.pdf.pdf", "gia-pdf.pdf"),
])
def test_i_nomi_dei_file(nome, atteso):
    assert D.nome_sicuro(nome) == atteso


# ---------- il backend li serve ----------

def test_il_backend_serve_solo_i_pdf_dichiarati(pack, make_client, monkeypatch):
    D.aggiungi(pack, "guida.pdf", GUIDA, backend=BACKEND)
    (pack / "documenti" / "segreto.pdf").write_bytes(GUIDA)          # c'e' ma non e' dichiarato
    monkeypatch.setenv("PACK_DIR", str(pack))
    settings.cache_clear()
    client = make_client()
    try:
        r = client.get("/documenti/guida.pdf")
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert r.content == GUIDA and "inline" in r.headers["content-disposition"]
        for nome in ("segreto.pdf", "..%2Fpack.json", "nessuno.pdf"):
            assert client.get(f"/documenti/{nome}").status_code == 404, nome
    finally:
        client.__exit__(None, None, None)
        settings.cache_clear()


# ---------- il lint e la distillazione ----------

def test_il_lint_segnala_i_documenti_senza_diritti(pack):
    from app.wiki.config import WikiConfig
    from app.wiki.lint import Lint

    D.aggiungi(pack, "con.pdf", GUIDA, diritti="CC BY", backend=BACKEND)
    D.aggiungi(pack, "senza.pdf", GUIDA, backend=BACKEND)
    lint = Lint(WikiConfig.load(pack / "pack.json"), SourcesConfig.load(pack / "sources.json"))
    (r,) = lint.documenti_senza_diritti()
    assert r.soggetto == "senza.pdf" and "Guida per cominciare" in r.messaggio
    assert "documento-senza-diritti" in {x.categoria for x in lint.run()}


def test_la_distillazione_di_un_capitolo_porta_la_citazione_alla_pagina(pack, monkeypatch, capsys):
    from app.wiki import cli

    D.aggiungi(pack, "guida.pdf", GUIDA, backend=BACKEND)
    monkeypatch.setenv("PACK_DIR", str(pack))
    settings.cache_clear()
    visti = []

    def modello(sistema, utente):
        visti.append(utente)
        return "NESSUNA"

    monkeypatch.setattr(cli, "completa", modello)
    monkeypatch.setattr(cli, "_preflight", lambda: True)
    try:
        cli.main(["--config", str(pack / "pack.json"), "--sources", str(pack / "sources.json"),
                  "ingest", "--no-approva", "--solo", "guida-p3"])
    finally:
        settings.cache_clear()
    assert visti and any(f"({BACKEND}/documenti/guida.pdf#page=3)" in u for u in visti)


# ---------- dal cruscotto ----------

@pytest.fixture
def cruscotto(pack, make_client, monkeypatch):
    from tests.test_cruscotto import PASSWORD, SEGRETO, _entra
    from app.admin.sicurezza import hash_password

    monkeypatch.setenv("PACK_DIR", str(pack))
    monkeypatch.setenv("BACKEND_URL_PUBBLICO", BACKEND)
    monkeypatch.setenv("ADMIN_UTENTE", "roberto")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", hash_password(PASSWORD))
    monkeypatch.setenv("ADMIN_SEGRETO", SEGRETO)
    settings.cache_clear()
    client = make_client()
    _entra(client)
    client.pack = pack
    yield client
    client.__exit__(None, None, None)
    settings.cache_clear()


def _carica(client, dati, **q):
    from urllib.parse import urlencode
    return client.post("/admin/sorgenti/documento?" + urlencode({"nome": "Guida.pdf", **q}),
                       content=dati, headers={"Content-Type": "application/pdf"})


def test_si_carica_dal_cruscotto_e_si_vede_nella_pagina(cruscotto):
    r = _carica(cruscotto, GUIDA, diritti="CC BY", natura="istituzionale")
    assert r.status_code == 200, r.text
    assert r.json() == {"file": "guida.pdf", "titolo": "Guida per cominciare", "pagine": 4, "capitoli": 2,
                        "invariato": False}
    t = cruscotto.get("/admin/sorgenti?documento=guida.pdf").text
    assert "Caricato «Guida per cominciare»: 4 pagine" in t
    assert f'href="{BACKEND}/documenti/guida.pdf"' in t and "CC BY" in t and "istituzionale" in t
    assert _carica(cruscotto, GUIDA, diritti="CC BY", natura="istituzionale").json()["invariato"] is True


@pytest.mark.parametrize("dati, q, codice, frase", [
    (b"<html>no</html>", {}, 422, "non è un PDF"),
    (pdf([[], [], []]), {}, 422, "fatto di immagini"),
    (b"", {}, 422, "Nessun file"),
    (GUIDA, {"natura": "inventata"}, 422, "non è una natura"),
    (GUIDA, {"indirizzo": "www.sito.it/x"}, 422, "si scrive intero"),
])
def test_cio_che_non_si_carica_lo_dice(cruscotto, dati, q, codice, frase):
    r = _carica(cruscotto, dati, **q)
    assert r.status_code == codice and frase in r.json()["detail"]
    assert D.elenco(cruscotto.pack) == []


def test_troppo_grande_si_ferma_prima_di_leggere(cruscotto, monkeypatch):
    monkeypatch.setattr(D, "DIMENSIONE_MAX", 100)
    r = _carica(cruscotto, GUIDA)
    assert r.status_code == 413 and "troppo grande" in r.json()["detail"]


def test_si_toglie_dal_cruscotto(cruscotto):
    _carica(cruscotto, GUIDA)
    r = cruscotto.post("/admin/sorgenti/documento/togli", content="file=guida.pdf",
                       headers={"Content-Type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.status_code == 303 and D.elenco(cruscotto.pack) == []
    assert "Documento tolto" in cruscotto.get("/admin/sorgenti?fatto=tolto").text
    assert cruscotto.post("/admin/sorgenti/documento/togli", content="file=guida.pdf",
                          headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 404


@pytest.mark.parametrize("url", ["/admin/sorgenti/documento", "/admin/sorgenti/documento/togli"])
def test_caricare_e_togliere_vogliono_l_accesso(make_client, url):
    client = make_client()
    try:
        assert client.post(url, content=GUIDA, follow_redirects=False).status_code == 303
    finally:
        client.__exit__(None, None, None)
