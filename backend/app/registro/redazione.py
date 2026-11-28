"""Toglie i contatti da un testo prima che arrivi su disco.

Chi scrive al chatbot a volte lascia la sua email o il suo numero, perche'
spera di essere richiamato. Il registro serve a capire dove la conoscenza
manca, non chi ha scritto: i contatti si sostituiscono prima della
scrittura, con espressioni regolari. E' deterministico e non manda il testo
a nessuno; un falso positivo costa una parola, un contatto sfuggito su
disco costa di piu'.

I nomi di persona non si toccano: riconoscerli non e' deterministico, e
chiederlo a un modello vorrebbe dire mandargli il testo da proteggere.
"""
from __future__ import annotations

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Sedici caratteri: sei lettere, due cifre, il mese, due cifre, il comune,
# il controllo. Le cifre possono essere sostituite da lettere (omocodia).
_N = "[0-9LMNPQRSTUV]"
CODICE_FISCALE = re.compile(
    rf"\b[A-Z]{{6}}{_N}{{2}}[ABCDEHLMPRST]{_N}{{2}}[A-Z]{_N}{{3}}[A-Z]\b",
    re.IGNORECASE,
)

# Da otto a quindici cifre, con +, 00 o niente davanti, separate da spazi,
# punti o trattini. Non preceduto da una lettera, cosi' NCT01234567 resta un
# codice di studio; non toccato da una barra, cosi' un indirizzo resta com'e'.
TELEFONO = re.compile(r"(?<![\w/])(?:\+|00)?\d(?:[ .\-]?\d){7,14}(?![\w/])")

# Una data scritta con punti o trattini ha otto cifre e somiglia a un numero.
_DATA = re.compile(r"^\d{1,2}[.\-]\d{1,2}[.\-]\d{2,4}$")


def _telefono(m: re.Match[str]) -> str:
    return m.group(0) if _DATA.match(m.group(0)) else "[telefono]"


def redigi(testo: str) -> str:
    """Il testo con email, codici fiscali e telefoni sostituiti."""
    if not testo:
        return testo
    testo = EMAIL.sub("[email]", testo)
    testo = CODICE_FISCALE.sub("[codice fiscale]", testo)
    return TELEFONO.sub(_telefono, testo)
