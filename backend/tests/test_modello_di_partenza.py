"""Il modello di partenza: un chatbot nuovo non parte da vuoto."""
from __future__ import annotations

import re
from pathlib import Path

from app.admin import prompt
from app.agent.regole import CATALOGO
from app.pack import forma, vocabolario
from app.wiki.config import WikiConfig
from tests.pacco import PACK

MODELLO = prompt.MODELLO


def _testi(cartella: Path) -> str:
    return "\n".join(
        f.read_text(encoding="utf-8") for f in sorted(cartella.rglob("*"))
        if f.is_file() and f.suffix in (".md", ".json")
    )


def test_il_modello_passa_il_controllo_del_pack():
    assert forma(MODELLO) == []


def test_il_modello_non_nomina_un_dominio():
    """Ne' quello del pack di esempio da cui e' ricavato."""
    testo = _testi(MODELLO)
    trovate = [p for p in vocabolario(PACK) if re.search(rf"\b{re.escape(p)}", testo, re.IGNORECASE)]
    assert trovate == []


def test_il_modello_accende_le_regole_comuni_e_non_ha_strumenti():
    wiki = WikiConfig.load(MODELLO / "pack.json")
    assert {r.nome for r in wiki.guardrail} == set(CATALOGO)
    assert all(r.comune for r in wiki.guardrail)
    assert '"servers": []' in (MODELLO / "mcp_servers.json").read_text()


def test_le_parti_da_riempire_sono_segnate():
    sistema = (MODELLO / "prompts" / "sistema.md").read_text()
    assert "[[" in sistema and "]]" in sistema


def test_il_cruscotto_offre_di_ripartire_dal_modello():
    assert prompt.di_partenza("sistema") == (MODELLO / "prompts" / "sistema.md").read_text()
    assert prompt.di_partenza("ripiego")
    assert prompt.di_partenza("guardrail-0") == ""
