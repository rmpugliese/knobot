"""Deposito delle sorgenti su disco.

Una sorgente riflette il sito e nient'altro: «immutabile» significa che non la
modifichiamo noi. Una modifica sul sito sovrascrive il file, e la storia resta
in git — cosa che alla Fase 5 permette di rispondere a «da quando questa pagina
della wiki e' rimasta indietro rispetto alla fonte?».
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any

from .config import SourcesConfig
from .convert import to_markdown, word_count

STATE_FILE = ".sync_state.json"
INDEX_FILE = "INDEX.md"
FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


@dataclass
class Source:
    id: int
    tipo: str
    slug: str
    url: str
    titolo: str
    pubblicato: str
    modificato: str
    categorie: list[str]
    natura: str
    parole: int
    corpo: str
    nota_revisione: str = ""
    # Campi in piu' di un tipo di sorgente: per un documento PDF il file, le
    # pagine del capitolo e la nota sui diritti.
    altri: dict[str, str] = field(default_factory=dict)

    def render(self) -> str:
        righe = [
            "---",
            f"id: {self.id}",
            f"tipo: {self.tipo}",
            f"slug: {self.slug}",
            f"url: {self.url}",
            # json.dumps produce uno scalare fra virgolette valido anche in YAML:
            # evita di dover gestire a mano due punti e apici nei titoli.
            f"titolo: {json.dumps(self.titolo, ensure_ascii=False)}",
            f"pubblicato: {self.pubblicato}",
            f"modificato: {self.modificato}",
            f"categorie: [{', '.join(json.dumps(c, ensure_ascii=False) for c in self.categorie)}]",
            f"natura: {self.natura}",
            f"parole: {self.parole}",
        ]
        if self.nota_revisione:
            righe.append(f"nota_revisione: {json.dumps(self.nota_revisione, ensure_ascii=False)}")
        for chiave, valore in self.altri.items():
            if valore:
                righe.append(f"{chiave}: {json.dumps(str(valore), ensure_ascii=False)}")
        righe.append("---")
        return "\n".join(righe) + f"\n\n# {self.titolo}\n\n{self.corpo}\n"


@dataclass
class Report:
    aggiunti: list[str] = field(default_factory=list)
    aggiornati: list[str] = field(default_factory=list)
    invariati: list[str] = field(default_factory=list)
    saltati: list[tuple[str, str]] = field(default_factory=list)
    rimossi: list[str] = field(default_factory=list)
    avvisi: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"{len(self.aggiunti)} aggiunti, {len(self.aggiornati)} aggiornati, "
            f"{len(self.invariati)} invariati, {len(self.saltati)} saltati, "
            f"{len(self.rimossi)} rimossi"
        )


def clean_title(raw: str) -> str:
    from bs4 import BeautifulSoup

    return " ".join(unescape(BeautifulSoup(raw, "html.parser").get_text()).split())


def build_source(item: dict[str, Any], config: SourcesConfig, categories: dict[int, str]) -> Source | None:
    """Costruisce una sorgente da un elemento dell'API, o None se va saltato."""
    corpo = to_markdown(item["content"]["rendered"], config.noise_selectors)
    if not corpo.strip():
        return None

    nomi = [categories.get(cid, str(cid)) for cid in item.get("categories", [])]
    natura, _ = config.nature_for(item["type"], nomi, clean_title(item["title"]["rendered"]))

    return Source(
        id=item["id"],
        tipo=config.types.get(f"{item['type']}s", config.types.get(item["type"], item["type"])),
        slug=item["slug"],
        url=item["link"],
        titolo=clean_title(item["title"]["rendered"]),
        pubblicato=item["date"][:10],
        modificato=item["modified_gmt"][:10],
        categorie=nomi,
        natura=natura,
        parole=word_count(corpo),
        corpo=corpo,
        nota_revisione=config.review_notes.get(item["slug"], ""),
    )


class SourceStore:
    def __init__(self, directory: Path) -> None:
        self.dir = directory

    # ---------- scrittura ----------

    def path_for(self, source: Source) -> Path:
        candidate = self.dir / f"{source.slug}.md"
        existing = self.read_frontmatter(candidate)
        if existing and int(existing.get("id", source.id)) != source.id:
            # Stesso slug fra un articolo e una pagina: nessuna sovrascrittura
            # silenziosa, il secondo prende un nome distinto.
            return self.dir / f"{source.slug}-{source.id}.md"
        return candidate

    def write(self, source: Source, dry_run: bool = False) -> str:
        path = self.path_for(source)
        nuovo = source.render()
        if path.exists():
            if path.read_text(encoding="utf-8") == nuovo:
                return "invariato"
            stato = "aggiornato"
        else:
            stato = "aggiunto"
        if not dry_run:
            self.dir.mkdir(parents=True, exist_ok=True)
            path.write_text(nuovo, encoding="utf-8")
        return stato

    # ---------- lettura ----------

    def files(self) -> list[Path]:
        if not self.dir.exists():
            return []
        return sorted(p for p in self.dir.glob("*.md") if p.name != INDEX_FILE)

    @staticmethod
    def read_frontmatter(path: Path) -> dict[str, Any] | None:
        if not path.exists():
            return None
        match = FRONTMATTER.match(path.read_text(encoding="utf-8"))
        if not match:
            return None
        data: dict[str, Any] = {}
        for line in match.group(1).splitlines():
            if ": " not in line:
                continue
            key, _, value = line.partition(": ")
            value = value.strip()
            if value.startswith("[") and value.endswith("]"):
                inner = value[1:-1].strip()
                data[key] = json.loads(f"[{inner}]") if inner else []
            elif value.startswith('"'):
                data[key] = json.loads(value)
            elif value.isdigit():
                data[key] = int(value)
            else:
                data[key] = value
        return data

    def body(self, path: Path) -> str:
        text = path.read_text(encoding="utf-8")
        return FRONTMATTER.sub("", text, count=1).strip()

    def all_frontmatter(self) -> list[tuple[Path, dict[str, Any]]]:
        out = []
        for path in self.files():
            data = self.read_frontmatter(path)
            if data:
                out.append((path, data))
        return out

    # ---------- manutenzione ----------

    def prune(self, live_ids: set[int], dry_run: bool = False) -> list[str]:
        """Toglie le sorgenti del sito che il sito non ha piu'. I documenti
        caricati a mano non vengono dal sito, e restano."""
        removed = []
        for path, data in self.all_frontmatter():
            if data.get("tipo") == "documento":
                continue
            if int(data.get("id", -1)) not in live_ids:
                removed.append(path.name)
                if not dry_run:
                    path.unlink()
        return removed

    def write_index(self, dry_run: bool = False) -> int:
        entries = self.all_frontmatter()
        righe = [
            "# Indice delle sorgenti",
            "",
            "Generato da `python -m app.sources sync`. Non modificare a mano:",
            "le sorgenti riflettono il sito, e le modifiche vanno fatte sul sito.",
            "",
            f"Documenti: {len(entries)}",
            "",
            "| File | Titolo | Natura | Pubblicato | Modificato | Parole |",
            "|---|---|---|---|---|---|",
        ]
        for path, data in sorted(entries, key=lambda e: e[1].get("natura", "") + e[0].name):
            titolo = str(data.get("titolo", "")).replace("|", "\\|")
            righe.append(
                f"| [{path.stem}]({path.name}) | [{titolo}]({data.get('url', '')}) "
                f"| {data.get('natura', '')} | {data.get('pubblicato', '')} "
                f"| {data.get('modificato', '')} | {data.get('parole', '')} |"
            )
        if not dry_run:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / INDEX_FILE).write_text("\n".join(righe) + "\n", encoding="utf-8")
        return len(entries)

    # ---------- stato ----------

    def load_state(self) -> dict[str, Any]:
        path = self.dir / STATE_FILE
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {}

    def save_state(self, state: dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / STATE_FILE).write_text(
            json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "")
