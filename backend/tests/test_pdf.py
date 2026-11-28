"""Leggere un PDF: pagine, pulizia, scansionati, capitoli."""
from __future__ import annotations

import pytest

from app.sources import pdf as P
from tests.pdf_finto import pdf


def _p(n: int, *righe: str) -> list[str]:
    """Una pagina con intestazione e piede che si ripetono."""
    return ["Guida alle api - edizione 2026", *righe, f"Pagina {n} di 6"]


GUIDA = [
    _p(1, "Introduzione", "Questa guida spiega come si cura", "un apiario per tutto l'anno."),
    _p(2, "La primavera porta le prime fioriture e le colonie", "crescono in fretta."),
    _p(3, "Capitolo 2. La varroa", "La varroa e' un acaro che si combat-", "te con trattamenti mirati."),
    _p(4, "I trattamenti si fanno in autunno, dopo il raccolto."),
    _p(5, "Capitolo 3. Il miele", "Il miele si raccoglie quando i favi sono opercolati."),
    _p(6, "La smielatura si fa in una stanza pulita."),
]
INDICE = [("Introduzione", 1), ("La varroa", 3), ("Il miele", 5)]


def test_il_testo_pagina_per_pagina_senza_intestazioni_e_ricucito():
    doc = P.leggi(pdf(GUIDA, INDICE, titolo="Guida alle api"))
    assert doc.titolo == "Guida alle api" and len(doc.pagine) == 6
    assert "Guida alle api - edizione" not in doc.pagine[0] and "Pagina 1 di 6" not in doc.pagine[0]
    assert "come si cura un apiario per tutto l'anno." in doc.pagine[0]       # stesso paragrafo
    assert "si combatte con trattamenti mirati." in doc.pagine[2]             # parola spezzata
    assert "Capitolo 2. La varroa\n\nLa varroa" in doc.pagine[2]               # titolo a parte
    assert not doc.scansionato
    assert doc.indice == INDICE


def test_i_capitoli_vengono_dall_indice():
    caps = P.capitoli(P.leggi(pdf(GUIDA, INDICE)))
    assert [(c.titolo, c.dal, c.al) for c in caps] == [("Introduzione", 1, 2), ("La varroa", 3, 4), ("Il miele", 5, 6)]
    assert "trattamenti si fanno in autunno" in caps[1].testo and "smielatura" not in caps[1].testo


def test_un_indice_in_disordine_e_le_pagine_prima_del_primo_capitolo():
    caps = P.capitoli(P.leggi(pdf(GUIDA, [("Il miele", 5), ("La varroa", 3), ("Doppione", 3)])))
    assert [(c.titolo, c.dal, c.al) for c in caps] == [("Inizio", 1, 2), ("La varroa", 3, 4), ("Il miele", 5, 6)]


def test_senza_indice_gruppi_di_pagine_entro_il_massimo():
    doc = P.leggi(pdf(GUIDA))
    assert [(c.titolo, c.dal, c.al) for c in P.capitoli(doc)] == [("Pagine 1–6", 1, 6)]
    piccoli = P.capitoli(doc, massimo=120)
    assert len(piccoli) > 1 and piccoli[0].dal == 1 and piccoli[-1].al == 6
    assert all(b.dal == a.al + 1 for a, b in zip(piccoli, piccoli[1:]))       # nessuna pagina persa


def test_un_capitolo_troppo_lungo_si_divide_in_parti():
    caps = P.capitoli(P.leggi(pdf(GUIDA, [("Tutto", 1)])), massimo=150)
    assert len(caps) > 1 and caps[0].titolo == "Tutto (parte 1)"
    assert caps[0].dal == 1 and caps[-1].al == 6


def test_uno_scansionato_si_riconosce():
    doc = P.leggi(pdf([[], [], [], [], ["Una didascalia breve."]]))
    assert doc.scansionato


@pytest.mark.parametrize("dati, messaggio", [
    (b"<html>non sono un pdf</html>", "non è un PDF"),
    (b"%PDF-1.7\nrotto e basta", "non si legge"),
    (pdf(GUIDA, password="segreta"), "password"),
])
def test_un_file_che_non_si_legge_lo_dice(dati, messaggio):
    with pytest.raises(P.PdfIllegibile, match=messaggio):
        P.leggi(dati)
