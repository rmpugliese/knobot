"""Configurazione dell'origine delle sorgenti.

Indirizzo, filtri e mappa delle categorie stanno qui e non nel codice: alla
Fase 12 un altro pack usera' lo stesso importatore cambiando solo questo file.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import settings

# Precedenza fra nature. Una testimonianza resta una testimonianza anche se
# porta altre categorie: in caso di dubbio vince il trattamento piu' prudente,
# perche' l'errore costoso e' scambiare un racconto per divulgazione.
NATURE_PRIORITY = {
    "testimonianza": 0,
    "istituzionale": 1,
    "notiziario": 2,
    "divulgativo": 3,
}


@dataclass(frozen=True)
class SourcesConfig:
    site: str
    output_dir: Path
    other_language_markers: tuple[str, ...] = ("/en/",)
    types: dict[str, str] = field(default_factory=lambda: {"posts": "articolo"})
    # Alcune serie si riconoscono dal titolo e non dalla categoria: i numeri
    # bimestrali stanno tutti in «Ricerca» insieme agli articoli normali.
    nature_by_title: dict[str, str] = field(default_factory=dict)
    exclude_slugs: frozenset[str] = frozenset()
    nature_by_type: dict[str, str] = field(default_factory=dict)
    nature_by_category: dict[str, str] = field(default_factory=dict)
    default_nature: str = "divulgativo"
    review_notes: dict[str, str] = field(default_factory=dict)
    noise_selectors: tuple[str, ...] = ()
    # Da dove vengono le pagine (Fase 11b): «wordpress», «sitemap» o «elenco».
    origine: str = "wordpress"
    sitemap: str = ""
    indirizzi: tuple[str, ...] = ()
    # I percorsi che non si importano, come «/tag/» o «/author/»: una
    # sitemap elenca anche archivi e pagine di servizio.
    escludi_percorsi: tuple[str, ...] = ()
    # Le pagine di un sito qualunque non hanno categorie: la natura si
    # decide anche dal percorso, come «/storie/» -> testimonianza.
    nature_by_path: dict[str, str] = field(default_factory=dict)
    # Secondi fra una pagina e l'altra: un sito altrui non si martella.
    pausa: float = 1.0

    @classmethod
    def load(cls, path: Path | None = None) -> SourcesConfig:
        path = path or settings().pack_path / "sources.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        output = Path(raw.get("output_dir", "wiki/sources"))
        return cls(
            site=raw["site"].rstrip("/"),
            # Relativo al pack, come i percorsi di pack.json: un pack si
            # sposta come una cartella sola.
            output_dir=output if output.is_absolute() else path.parent / output,
            other_language_markers=tuple(raw.get("other_language_markers", ["/en/"])),
            types=raw.get("types", {"posts": "articolo"}),
            exclude_slugs=frozenset(raw.get("exclude_slugs", [])),
            nature_by_type=raw.get("nature_by_type", {}),
            nature_by_category=raw.get("nature_by_category", {}),
            nature_by_title=raw.get("nature_by_title", {}),
            default_nature=raw.get("default_nature", "divulgativo"),
            review_notes=raw.get("review_notes", {}),
            noise_selectors=tuple(raw.get("noise_selectors", [])),
            origine=str(raw.get("origine", "wordpress")),
            sitemap=str(raw.get("sitemap", "")).strip(),
            indirizzi=tuple(str(u).strip() for u in raw.get("indirizzi", []) if str(u).strip()),
            escludi_percorsi=tuple(str(e).strip() for e in raw.get("escludi_percorsi", []) if str(e).strip()),
            nature_by_path={k: v for k, v in (raw.get("nature_by_path") or {}).items() if not k.startswith("//")},
            pausa=float(raw.get("pausa", 1.0)),
        )

    def escluso(self, url: str) -> bool:
        """Una pagina il cui percorso comincia con uno di quelli da escludere."""
        from urllib.parse import urlsplit
        percorso = urlsplit(url).path or "/"
        return any(percorso.startswith(e if e.startswith("/") else "/" + e) for e in self.escludi_percorsi)

    def is_other_language(self, link: str) -> bool:
        return any(marker in link for marker in self.other_language_markers)

    def nature_for(
        self, wp_type: str, categories: list[str], titolo: str = ""
    ) -> tuple[str, bool]:
        """Restituisce (natura, categoria_riconosciuta).

        La seconda voce dice se almeno una categoria era nella mappa: una
        categoria nuova sul sito non deve passare inosservata.
        """
        candidates = []
        for espressione, natura in self.nature_by_title.items():
            if titolo and re.search(espressione, titolo, re.IGNORECASE):
                candidates.append(natura)
        # WordPress restituisce il tipo al singolare ("post", "page"), la
        # configurazione lo dichiara al plurale: si accettano entrambi, perche'
        # una ricerca fallita qui manderebbe un documento nella natura
        # predefinita senza che nessuno se ne accorga.
        for chiave in (wp_type, f"{wp_type}s"):
            if chiave in self.nature_by_type:
                candidates.append(self.nature_by_type[chiave])
                break

        known = False
        for category in categories:
            mapped = self.nature_by_category.get(category)
            if mapped:
                candidates.append(mapped)
                known = True

        if not candidates:
            return self.default_nature, known or not categories
        return min(candidates, key=lambda n: NATURE_PRIORITY.get(n, 99)), known or not categories

    def natura_della_pagina(self, percorso: str, titolo: str) -> str:
        """La natura di una pagina di un sito qualunque: le regole per
        percorso e per titolo, con la stessa precedenza di WordPress."""
        candidati = [n for e, n in self.nature_by_path.items() if re.search(e, percorso, re.IGNORECASE)]
        candidati += [n for e, n in self.nature_by_title.items() if titolo and re.search(e, titolo, re.IGNORECASE)]
        if not candidati:
            return self.default_nature
        return min(candidati, key=lambda n: NATURE_PRIORITY.get(n, 99))

