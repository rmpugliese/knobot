"""Una pagina della wiki: lettura, scrittura, sezioni, collegamenti."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)
SECTION = re.compile(r"^## +(.+?) *$", re.MULTILINE)
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
WIKILINK = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)\]\]")


@dataclass
class Section:
    titolo: str
    corpo: str

    def links(self) -> list[tuple[str, str]]:
        return [(m.group(1), m.group(2)) for m in MARKDOWN_LINK.finditer(self.corpo)]

    @property
    def vuota(self) -> bool:
        return not self.corpo.strip()


@dataclass
class Page:
    slug: str
    nome: str
    tipo: str
    aggiornata: str = ""
    fonti: list[str] = field(default_factory=list)
    sezioni: list[Section] = field(default_factory=list)
    extra: dict[str, str] = field(default_factory=dict)

    # ---------- accesso ----------

    def section(self, titolo: str) -> Section | None:
        for s in self.sezioni:
            if s.titolo.lower() == titolo.lower():
                return s
        return None

    @property
    def titoli_sezioni(self) -> list[str]:
        return [s.titolo for s in self.sezioni]

    def wikilinks(self) -> list[str]:
        return [m.group(1) for s in self.sezioni for m in WIKILINK.finditer(s.corpo)]

    def all_links(self) -> list[tuple[str, str]]:
        return [link for s in self.sezioni for link in s.links()]

    # ---------- serializzazione ----------

    @classmethod
    def parse(cls, slug: str, text: str) -> Page | None:
        match = FRONTMATTER.match(text)
        if not match:
            return None

        dati: dict[str, object] = {}
        for riga in match.group(1).splitlines():
            if ": " not in riga:
                continue
            chiave, _, valore = riga.partition(": ")
            valore = valore.strip()
            if valore.startswith("[") and valore.endswith("]"):
                interno = valore[1:-1].strip()
                dati[chiave] = (
                    [v.strip().strip('"') for v in interno.split(",")] if interno else []
                )
            elif valore.startswith('"'):
                try:
                    dati[chiave] = json.loads(valore)
                except json.JSONDecodeError:
                    dati[chiave] = valore.strip('"')
            else:
                dati[chiave] = valore

        corpo = text[match.end():]
        # Il titolo di primo livello ripete `nome`: non e' una sezione.
        corpo = re.sub(r"^# .*?\n", "", corpo, count=1)

        sezioni: list[Section] = []
        tagli = list(SECTION.finditer(corpo))
        for i, taglio in enumerate(tagli):
            fine = tagli[i + 1].start() if i + 1 < len(tagli) else len(corpo)
            sezioni.append(Section(taglio.group(1).strip(), corpo[taglio.end():fine].strip()))

        noti = {"nome", "tipo", "aggiornata", "fonti"}
        return cls(
            slug=slug,
            nome=str(dati.get("nome", slug)),
            tipo=str(dati.get("tipo", "")),
            aggiornata=str(dati.get("aggiornata", "")),
            fonti=list(dati.get("fonti", [])) if isinstance(dati.get("fonti"), list) else [],
            sezioni=sezioni,
            extra={k: str(v) for k, v in dati.items() if k not in noti},
        )

    @classmethod
    def load(cls, path: Path) -> Page | None:
        return cls.parse(path.stem, path.read_text(encoding="utf-8"))

    def render(self) -> str:
        righe = [
            "---",
            f"nome: {json.dumps(self.nome, ensure_ascii=False)}",
            f"tipo: {self.tipo}",
            f"aggiornata: {self.aggiornata}",
            f"fonti: [{', '.join(self.fonti)}]",
        ]
        righe += [f"{k}: {v}" for k, v in self.extra.items()]
        righe.append("---")
        corpo = "\n\n".join(f"## {s.titolo}\n\n{s.corpo}".rstrip() for s in self.sezioni)
        return "\n".join(righe) + f"\n\n# {self.nome}\n\n{corpo}\n"
