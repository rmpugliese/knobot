"""Deposito delle pagine della wiki, indice e registro."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import WikiConfig
from .page import Page

# Senza MULTILINE `^` vale solo a inizio file e il registro risulta vuoto.
LOG_ENTRY = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] (\w+) \| (.+)$", re.MULTILINE)


@dataclass
class WikiStore:
    config: WikiConfig

    # ---------- pagine ----------

    def files(self) -> list[Path]:
        if not self.config.pages_dir.exists():
            return []
        return sorted(self.config.pages_dir.rglob("*.md"))

    def pages(self) -> list[Page]:
        out = []
        for path in self.files():
            page = Page.load(path)
            if page:
                out.append(page)
        return out

    def path_for(self, slug: str) -> Path:
        return self.config.pages_dir / f"{slug}.md"

    def get(self, slug: str) -> Page | None:
        path = self.path_for(slug)
        return Page.load(path) if path.exists() else None

    def write(self, page: Page, dry_run: bool = False) -> str:
        path = self.path_for(page.slug)
        nuovo = page.render()
        if path.exists():
            if path.read_text(encoding="utf-8") == nuovo:
                return "invariata"
            stato = "aggiornata"
        else:
            stato = "creata"
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(nuovo, encoding="utf-8")
        return stato

    @property
    def slugs(self) -> set[str]:
        return {p.stem for p in self.files()}

    # ---------- indice ----------

    def write_index(self, dry_run: bool = False) -> int:
        pagine = self.pages()
        per_tipo: dict[str, list[Page]] = {}
        for page in pagine:
            per_tipo.setdefault(page.tipo or "(senza tipo)", []).append(page)

        righe = [
            "# Indice della wiki",
            "",
            "Generato da `python -m app.wiki index`. Elenca le pagine esistenti con",
            "una riga di sintesi: è da qui che si parte per sapere di cosa parla la",
            "wiki prima di cercare.",
            "",
            f"Pagine: {len(pagine)}",
        ]
        for tipo in sorted(per_tipo):
            righe += ["", f"## {tipo}", ""]
            for page in sorted(per_tipo[tipo], key=lambda p: p.slug):
                sintesi = ""
                breve = page.section("In breve")
                if breve and not breve.vuota:
                    sintesi = " ".join(breve.corpo.split())[:160]
                righe.append(f"- [{page.slug}](pages/{page.slug}.md) — **{page.nome}** — {sintesi}")

        if not dry_run:
            self.config.index_file.parent.mkdir(parents=True, exist_ok=True)
            self.config.index_file.write_text("\n".join(righe) + "\n", encoding="utf-8")
        return len(pagine)

    # ---------- registro ----------

    def log(self, operazione: str, soggetto: str, pagine: list[str], note: str = "") -> None:
        """Aggiunge una voce al registro.

        Il prefisso è fisso perché il registro va letto anche con `grep`:
        `## [2026-09-13] ingest | <sorgente> | <pagine>`
        """
        riga = f"## [{date.today().isoformat()}] {operazione} | {soggetto} | {', '.join(pagine) or '(nessuna)'}"
        blocco = riga + (f"\n\n{note}\n" if note else "\n")
        self.config.log_file.parent.mkdir(parents=True, exist_ok=True)
        intestazione = ""
        if not self.config.log_file.exists():
            intestazione = (
                "# Registro della wiki\n\n"
                "Una voce per ogni ingest, query filata in wiki e passata di lint.\n"
                "Il prefisso è analizzabile: `grep '^## \\[' wiki/log.md`\n\n"
            )
        with self.config.log_file.open("a", encoding="utf-8") as fh:
            fh.write(intestazione + blocco + "\n")

    def log_entries(self) -> list[tuple[str, str, str]]:
        if not self.config.log_file.exists():
            return []
        testo = self.config.log_file.read_text(encoding="utf-8")
        return [(m.group(1), m.group(2), m.group(3)) for m in LOG_ENTRY.finditer(testo)]
