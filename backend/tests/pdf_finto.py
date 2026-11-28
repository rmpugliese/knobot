"""PDF veri, piccoli, scritti nei test: testo, indice, metadati, password."""
from __future__ import annotations

import io

from pypdf import PageObject, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def _pagina(righe: list[str]) -> PageObject:
    pagina = PageObject.create_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
    })
    pagina[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    comandi = []
    y = 740
    for riga in righe:
        testo = riga.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        comandi.append(f"BT /F1 11 Tf 72 {y} Td ({testo}) Tj ET")
        y -= 14
    flusso = DecodedStreamObject()
    flusso.set_data("\n".join(comandi).encode("latin-1"))
    pagina[NameObject("/Contents")] = flusso
    return pagina


def pdf(pagine: list[list[str]], indice: list[tuple[str, int]] | None = None,
        titolo: str = "", password: str = "") -> bytes:
    """`pagine`: le righe di ogni pagina (una pagina vuota e' un'immagine
    scansionata, per chi legge il testo). `indice`: (titolo, pagina da 1)."""
    w = PdfWriter()
    for righe in pagine:
        w.add_page(_pagina(righe))
    for t, p in indice or []:
        w.add_outline_item(title=t, page_number=p - 1)
    if titolo:
        w.add_metadata({"/Title": titolo})
    if password:
        w.encrypt(password)
    fuori = io.BytesIO()
    w.write(fuori)
    return fuori.getvalue()
