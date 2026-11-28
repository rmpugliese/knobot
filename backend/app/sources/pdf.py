"""Leggere un documento PDF: il testo pagina per pagina, e i capitoli.

Un PDF lungo non sta in una chiamata del modello, e la distillazione lavora
gia' una sorgente alla volta: ogni capitolo diventa una sorgente. I capitoli
vengono dall'indice del documento (i segnalibri di primo livello); senza
indice, dai gruppi di pagine che stanno entro la lunghezza massima. Ogni
capitolo sa da che pagina a che pagina va, cosi' la citazione puo' portare
chi legge alla pagina giusta.

Un PDF scansionato e' fatto di immagini: il testo non c'e', e senza OCR non
c'e' niente da distillare. Si riconosce e si dice; non e' un errore.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field

# Una pagina con meno caratteri di cosi' e' vuota, o e' un'immagine.
CARATTERI_MINIMI_PAGINA = 40
# Scansionato: quasi tutte le pagine senza testo.
QUOTA_SCANSIONATO = 0.8
# Quanto puo' essere lungo un capitolo: le sorgenti del sito arrivano a
# trentamila caratteri, e la distillazione le regge.
CARATTERI_MAX = 24000


class PdfIllegibile(ValueError):
    """Il file non si apre: non e' un PDF, e' rotto, o e' cifrato."""


@dataclass(frozen=True)
class Capitolo:
    titolo: str
    dal: int          # prima pagina, contando da 1
    al: int           # ultima pagina, compresa
    testo: str


@dataclass
class Documento:
    titolo: str                       # dai metadati, se c'e'
    pagine: list[str]                 # il testo, pagina per pagina (indice 0 = pagina 1)
    indice: list[tuple[str, int]] = field(default_factory=list)   # (titolo, pagina da 1)

    @property
    def scansionato(self) -> bool:
        if not self.pagine:
            return True
        vuote = sum(1 for p in self.pagine if len(p.strip()) < CARATTERI_MINIMI_PAGINA)
        return vuote / len(self.pagine) >= QUOTA_SCANSIONATO

    @property
    def caratteri(self) -> int:
        return sum(len(p) for p in self.pagine)


# ---------- leggere ----------

def leggi(dati: bytes) -> Documento:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    if not dati.lstrip()[:5].startswith(b"%PDF"):
        raise PdfIllegibile("il file non è un PDF: non comincia come un PDF")
    try:
        lettore = PdfReader(io.BytesIO(dati))
        if lettore.is_encrypted:
            try:
                ok = lettore.decrypt("")
            except Exception:  # noqa: BLE001 - pypdf solleva tipi diversi
                ok = 0
            if not ok:
                raise PdfIllegibile("il PDF è protetto da una password: va tolta prima di caricarlo")
        grezze = []
        for pagina in lettore.pages:
            try:
                grezze.append(pagina.extract_text() or "")
            except Exception:  # noqa: BLE001 - una pagina rotta non ferma le altre
                grezze.append("")
        indice = _indice(lettore)
        titolo = ""
        try:
            titolo = " ".join(str((lettore.metadata or {}).get("/Title") or "").split())
        except Exception:  # noqa: BLE001
            titolo = ""
    except PdfIllegibile:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        raise PdfIllegibile(f"il PDF non si legge: {exc}") from exc
    return Documento(titolo=titolo, pagine=pulisci(grezze), indice=indice)


def _indice(lettore) -> list[tuple[str, int]]:
    """I segnalibri di primo livello, con la loro pagina (da 1), in ordine di pagina."""
    try:
        voci = lettore.outline
    except Exception:  # noqa: BLE001 - un indice rotto vale come nessun indice
        return []
    fuori = []
    for voce in voci or []:
        if isinstance(voce, list):        # i figli del segnalibro precedente
            continue
        try:
            pagina = lettore.get_destination_page_number(voce)
        except Exception:  # noqa: BLE001
            continue
        titolo = " ".join(str(getattr(voce, "title", "") or "").split())
        if titolo and pagina is not None and pagina >= 0:
            fuori.append((titolo, pagina + 1))
    fuori.sort(key=lambda v: v[1])
    return fuori


# ---------- ripulire ----------

_FINE_FRASE = re.compile(r"[.!?:;»”\")\]]$")


def pulisci(pagine: list[str]) -> list[str]:
    """Il testo di ogni pagina, ricucito: via le intestazioni e i piedi che si
    ripetono, le parole spezzate a fine riga, gli a capo dentro i paragrafi."""
    righe = [[r.strip() for r in p.splitlines()] for p in pagine]
    ripetute = _intestazioni(righe)
    return [_ricuci([r for r in rr if r and _chiave(r) not in ripetute]) for rr in righe]


def _chiave(riga: str) -> str:
    """Una riga senza i numeri: «Pagina 3 di 40» e «Pagina 4 di 40» sono la stessa."""
    return re.sub(r"\d+", "#", riga.lower()).strip()


def _intestazioni(righe: list[list[str]]) -> set[str]:
    """Le righe che compaiono in cima o in fondo a piu' della meta' delle
    pagine: intestazioni, piedi, numeri di pagina."""
    con_testo = [rr for rr in righe if any(rr)]
    if len(con_testo) < 3:
        return set()
    conti: Counter[str] = Counter()
    for rr in con_testo:
        piene = [r for r in rr if r]
        bordi = {_chiave(r) for r in piene[:2] + piene[-2:]}
        conti.update(bordi)
    soglia = len(con_testo) / 2
    return {k for k, n in conti.items() if n > soglia and len(k) <= 120}


def _ricuci(righe: list[str]) -> str:
    paragrafi: list[str] = []
    corrente = ""
    for riga in righe:
        if not corrente:
            corrente = riga
        elif corrente.endswith("-") and riga[:1].islower():
            corrente = corrente[:-1] + riga                      # parola spezzata
        elif not _FINE_FRASE.search(corrente) and riga[:1].islower():
            corrente += " " + riga                               # stesso paragrafo
        else:
            paragrafi.append(corrente)
            corrente = riga
    if corrente:
        paragrafi.append(corrente)
    return "\n\n".join(paragrafi)


# ---------- i capitoli ----------

def capitoli(doc: Documento, massimo: int = CARATTERI_MAX) -> list[Capitolo]:
    """I capitoli dall'indice, o gruppi di pagine se l'indice non c'e'. Un
    capitolo piu' lungo del massimo si divide in parti."""
    n = len(doc.pagine)
    if not n:
        return []
    inizi = [(t, p) for t, p in doc.indice if 1 <= p <= n]
    pezzi: list[tuple[str, int, int]] = []
    if inizi:
        # Due segnalibri sulla stessa pagina: vale il primo, il capitolo e' uno.
        visti: list[tuple[str, int]] = []
        for t, p in inizi:
            if not visti or visti[-1][1] != p:
                visti.append((t, p))
        if visti[0][1] > 1:
            visti.insert(0, ("Inizio", 1))
        for i, (t, p) in enumerate(visti):
            fine = visti[i + 1][1] - 1 if i + 1 < len(visti) else n
            pezzi.append((t, p, fine))
    else:
        pezzi = [("", 1, n)]

    fuori: list[Capitolo] = []
    for titolo, dal, al in pezzi:
        parti = _per_pagine(doc, dal, al, massimo)
        for k, (d, a) in enumerate(parti, 1):
            testo = "\n\n".join(doc.pagine[i - 1] for i in range(d, a + 1) if doc.pagine[i - 1].strip())
            if not testo.strip():
                continue
            nome = titolo or (f"Pagine {d}–{a}" if d != a else f"Pagina {d}")
            if titolo and len(parti) > 1:
                nome = f"{titolo} (parte {k})"
            fuori.append(Capitolo(nome, d, a, testo))
    return fuori


def _per_pagine(doc: Documento, dal: int, al: int, massimo: int) -> list[tuple[int, int]]:
    """Le pagine da `dal` ad `al` in gruppi entro `massimo` caratteri. Una
    pagina sola piu' lunga del massimo resta intera: non si taglia a meta'."""
    gruppi: list[tuple[int, int]] = []
    inizio, lunghezza = dal, 0
    for p in range(dal, al + 1):
        quanto = len(doc.pagine[p - 1])
        if lunghezza and lunghezza + quanto > massimo:
            gruppi.append((inizio, p - 1))
            inizio, lunghezza = p, 0
        lunghezza += quanto
    gruppi.append((inizio, al))
    return gruppi
