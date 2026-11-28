"""Conversione da HTML del sito a markdown."""
from __future__ import annotations

from app.sources.convert import to_markdown, word_count

BLOCCHI = (".sharedaddy", ".jp-relatedposts", "script", "nav")


def test_i_blocchi_del_tema_spariscono():
    html = """
      <p>Contenuto vero.</p>
      <div class="sharedaddy">Condividi su Facebook</div>
      <div class="jp-relatedposts">Articoli correlati</div>
      <script>var x = 1;</script>
      <nav>Menu</nav>
    """
    out = to_markdown(html, BLOCCHI)
    assert "Contenuto vero." in out
    for rumore in ("Condividi", "correlati", "var x", "Menu"):
        assert rumore not in out


def test_video_incorporato_diventa_segnaposto_con_indirizzo():
    html = '<p>Guarda:</p><iframe title="Conferenza 2024" src="https://youtube.com/embed/abc"></iframe>'
    out = to_markdown(html)
    assert "[video: Conferenza 2024 — https://youtube.com/embed/abc]" in out


def test_video_senza_titolo_ne_ricava_uno():
    out = to_markdown('<iframe src="https://www.youtube.com/embed/xyz"></iframe>')
    assert "[video: video YouTube — https://www.youtube.com/embed/xyz]" in out


def test_immagine_diventa_segnaposto_con_testo_alternativo():
    out = to_markdown('<img src="https://sito.test/stupp.png" alt="Schema del ciclo Stupp">')
    assert "[immagine: Schema del ciclo Stupp — https://sito.test/stupp.png]" in out


def test_pagina_fatta_solo_di_video_non_resta_vuota():
    """Alcune pagine del sito sono costruite attorno a una conferenza
    registrata: scartare i media le farebbe sparire dalla conoscenza."""
    out = to_markdown('<iframe title="Videoconferenza" src="https://v.test/1"></iframe>')
    assert out.strip()
    assert "Videoconferenza" in out


def test_immagini_decorative_scartate():
    out = to_markdown('<img src="data:image/gif;base64,R0lGOD" alt="">')
    assert "[immagine" not in out


def test_entita_html_risolte():
    out = to_markdown("<p>L&#8217;immunoterapia &amp; la chemio</p>")
    assert "’" in out or "'" in out
    assert "&#8217;" not in out
    assert "&amp;" not in out


def test_titolo_di_primo_livello_abbassato():
    """Il titolo del documento sta gia' nell'intestazione: un h1 nel corpo
    creerebbe due titoli concorrenti."""
    out = to_markdown("<h1>Sezione</h1><p>testo</p>")
    assert "## Sezione" in out
    assert not out.startswith("# Sezione")


def test_conteggio_parole_sul_testo_non_sul_markup():
    n = word_count("## Titolo\n\nuna due tre [link](https://x.test) quattro")
    assert n <= 6
