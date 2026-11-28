"""Conversione da HTML del sito a markdown leggibile.

Questa fase importa e non interpreta: nessuna sintesi, nessuna riscrittura.
L'unico giudizio ammesso e' su cosa non e' conoscenza — menu, pulsanti di
condivisione, articoli correlati — perche' quei blocchi si ripetono su ogni
pagina e avvelenerebbero la ricerca.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, NavigableString
from markdownify import markdownify

_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t]+")


def _media_placeholder(kind: str, title: str, url: str) -> str:
    title = " ".join((title or "").split()) or "senza titolo"
    return f"\n\n[{kind}: {title} — {url}]\n\n" if url else f"\n\n[{kind}: {title}]\n\n"


def _youtube_title(src: str) -> str:
    if "youtube" in src or "youtu.be" in src:
        return "video YouTube"
    if "vimeo" in src:
        return "video Vimeo"
    if "spreaker" in src or "spotify" in src or "anchor" in src:
        return "audio"
    return "contenuto incorporato"


def _replace_media(soup: BeautifulSoup) -> None:
    """Sostituisce i media con segnaposto che ne conservano titolo e indirizzo.

    Alcune pagine del sito sono costruite quasi solo attorno a una conferenza
    registrata: scartare i media le renderebbe vuote e le farebbe sparire dalla
    conoscenza. Il segnaposto permette all'assistente di sapere che esistono e
    di indirizzarci una persona.
    """
    for tag in soup.find_all("iframe"):
        src = tag.get("src") or tag.get("data-src") or ""
        title = tag.get("title") or _youtube_title(src)
        kind = "audio" if "audio" in _youtube_title(src) else "video"
        tag.replace_with(NavigableString(_media_placeholder(kind, title, src)))

    for name, kind in (("video", "video"), ("audio", "audio")):
        for tag in soup.find_all(name):
            src = tag.get("src") or ""
            if not src:
                source = tag.find("source")
                src = source.get("src", "") if source else ""
            title = tag.get("title") or f"{kind} incorporato"
            tag.replace_with(NavigableString(_media_placeholder(kind, title, src)))

    for tag in soup.find_all("img"):
        src = tag.get("src") or tag.get("data-src") or ""
        alt = tag.get("alt") or tag.get("title") or "immagine"
        # Le immagini decorative del tema non portano informazione.
        if not src or "spacer" in src or src.startswith("data:"):
            tag.decompose()
            continue
        tag.replace_with(NavigableString(_media_placeholder("immagine", alt, src)))


def to_markdown(html: str, noise_selectors: tuple[str, ...] = ()) -> str:
    soup = BeautifulSoup(html or "", "html.parser")

    for selector in noise_selectors:
        for node in soup.select(selector):
            node.decompose()

    _replace_media(soup)

    text = markdownify(str(soup), heading_style="ATX", escape_asterisks=False, escape_underscores=False)

    # Il titolo del documento sta gia' nell'intestazione del file: un h1 nel
    # corpo creerebbe due titoli concorrenti nella stessa pagina, e alla Fase 4
    # le sezioni si ricavano dai livelli.
    text = re.sub(r"^# (?!#)", "## ", text, flags=re.MULTILINE)

    text = _SPACES.sub(" ", text)
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip()


def plain_text(markdown: str) -> str:
    """Testo senza marcatori, per contare le parole e per la ricerca."""
    text = re.sub(r"^#{1,6}\s+", "", markdown, flags=re.MULTILINE)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_`>|-]", " ", text)
    return " ".join(text.split())


def word_count(markdown: str) -> int:
    return len(plain_text(markdown).split())
