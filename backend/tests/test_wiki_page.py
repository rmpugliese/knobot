"""Lettura e scrittura di una pagina della wiki."""
from __future__ import annotations

from app.wiki.page import Page

TESTO = """---
nome: "Temozolomide"
tipo: entita/prodotto
aggiornata: 2026-09-13
fonti: [protocollo-stupp, temozolomide-effetti]
---

# Temozolomide

## In breve

Un farmaco chemioterapico usato nel glioblastoma.

## Che cos'è

Agisce danneggiando il DNA delle cellule ([Il protocollo Stupp](https://sito.test/stupp/), 2021).

## Collegate

[[radioterapia]], [[mgmt-metilato]]

## Per approfondire

- [Il protocollo Stupp](https://sito.test/stupp/) — 2021
"""


def test_intestazione_letta():
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    assert page.nome == "Temozolomide"
    assert page.tipo == "entita/prodotto"
    assert page.fonti == ["protocollo-stupp", "temozolomide-effetti"]


def test_sezioni_divise_correttamente():
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    assert page.titoli_sezioni == ["In breve", "Che cos'è", "Collegate", "Per approfondire"]
    assert "chemioterapico" in page.section("In breve").corpo


def test_il_titolo_di_primo_livello_non_e_una_sezione():
    """`# Temozolomide` ripete il nome: non deve diventare una sezione."""
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    assert "Temozolomide" not in page.titoli_sezioni


def test_collegamenti_estratti_dalla_sezione():
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    links = page.section("Che cos'è").links()
    assert links == [("Il protocollo Stupp", "https://sito.test/stupp/")]


def test_rimandi_interni():
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    assert page.wikilinks() == ["radioterapia", "mgmt-metilato"]


def test_senza_intestazione_non_e_una_pagina():
    assert Page.parse("x", "# Solo un titolo\n\ntesto") is None


def test_scrittura_e_rilettura_sono_stabili():
    page = Page.parse("temozolomide", TESTO)
    assert page is not None
    riletta = Page.parse("temozolomide", page.render())
    assert riletta is not None
    assert riletta.nome == page.nome
    assert riletta.fonti == page.fonti
    assert riletta.titoli_sezioni == page.titoli_sezioni


def test_sezione_vuota_riconosciuta():
    page = Page.parse("x", "---\nnome: X\ntipo: concetto\nfonti: []\n---\n\n# X\n\n## In breve\n\n## Che cos'è\n\ntesto\n")
    assert page is not None
    assert page.section("In breve").vuota
    assert not page.section("Che cos'è").vuota
