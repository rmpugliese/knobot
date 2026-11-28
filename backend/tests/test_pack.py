"""Il pack: quale chatbot serve questo processo.

La piattaforma e' una sola; la LLM wiki e la configurazione di ogni chatbot
stanno in una cartella a parte, indicata da PACK_DIR.
"""
import json

import pytest

from app.config import PackMancante, pack_path, settings
from app.sources.config import SourcesConfig
from tests.conftest import TOKEN
from tests.pacco import PACK


def test_senza_pack_dir_non_si_parte():
    """Partire con una wiki vuota vorrebbe dire rispondere «su questo non
    abbiamo nulla» a ogni domanda, senza che nessuno capisca perche'."""
    for vuoto in (None, "", "  "):
        with pytest.raises(PackMancante, match="PACK_DIR"):
            pack_path(vuoto)


def test_una_cartella_senza_pack_json_non_e_un_pack(tmp_path):
    with pytest.raises(PackMancante, match="pack.json"):
        pack_path(tmp_path)


def test_una_cartella_con_pack_json_e_un_pack(tmp_path):
    (tmp_path / "pack.json").write_text("{}", encoding="utf-8")
    assert pack_path(tmp_path) == tmp_path.resolve()


def test_le_sorgenti_stanno_dentro_il_pack(tmp_path):
    """Un pack si sposta come una cartella sola: i suoi percorsi sono suoi."""
    file = tmp_path / "sources.json"
    file.write_text(json.dumps({"site": "https://esempio.it/", "output_dir": "wiki/sources"}))
    assert SourcesConfig.load(file).output_dir == tmp_path / "wiki" / "sources"


def test_il_registro_mcp_e_del_pack():
    assert settings().mcp_servers_path == settings().pack_path / "mcp_servers.json"


def test_health_dice_quale_pack(client):
    assert client.get("/health").json()["pack"] == settings().pack_path.name


# ---------- il motore non sa del dominio ----------

def test_il_motore_non_contiene_il_vocabolario_del_pack_di_esempio():
    """Ogni pack dichiara le parole del suo dominio. Trovate nel motore
    vorrebbero dire che il dominio e' entrato nel codice. Le prove di ogni
    pack fanno lo stesso controllo con il loro vocabolario."""
    from app.pack import vocabolario, vocabolario_nel_motore

    parole = vocabolario(PACK)
    assert parole
    trovate = vocabolario_nel_motore(parole)
    assert not trovate, "\n".join(str(t) for t in trovate)


def test_il_controllo_trova_cio_che_cerca():
    """Un controllo che non trova niente perche' non guarda e' peggio di
    nessun controllo: si prova su una frase che il motore dice davvero."""
    from app.pack import vocabolario_nel_motore

    trovate = vocabolario_nel_motore(("SELEZIONE FATTA DAL CODICE",))
    assert any(t.file.endswith("riduzione.py") for t in trovate)
    assert all(t.riga > 0 for t in trovate)


def test_commenti_e_docstring_non_contano():
    """I commenti raccontano perche' il codice e' cosi', spesso con un
    esempio vero di un dominio: «curcumina» e «Phoenix» stanno nei commenti e
    nelle docstring della riduzione, e il widget nomina NCT01 in un commento."""
    from app.pack import vocabolario_nel_motore

    assert vocabolario_nel_motore(("curcumina", "Phoenix", "NCT01")) == []


def test_una_parola_si_cerca_all_inizio_di_una_parola():
    from app.pack import vocabolario_nel_motore

    # «nct» sta dentro «function» in ogni file del widget.
    assert vocabolario_nel_motore(("nct",)) == []


# ---------- la forma ----------

def test_il_pack_di_esempio_ha_la_forma_giusta():
    from app.pack import forma

    assert forma(PACK) == []


def test_la_forma_dice_cosa_manca(tmp_path):
    from app.pack import forma

    (tmp_path / "pack.json").write_text(json.dumps({
        "pages_dir": "wiki/pages", "index_file": "wiki/index.md", "log_file": "wiki/log.md",
        "schema_file": "wiki/SCHEMA.md", "map_file": "wiki/MAPPA.md",
        "prompt_sistema": "prompts/sistema.md",
        "families": {"concetto": {"redazione": "prompts/wiki/concetto.md"}},
        "types": {"concetto": "concetto", "entita/x": "entita"},
        "guardrail": {"regole": [{"nome": "senza-casi", "regola": "Una regola."}]},
    }), encoding="utf-8")
    (tmp_path / "mcp_servers.json").write_text(json.dumps({"servers": [
        {"name": "s", "enabled": False, "tools": {"t": {"etichetta": "x"}, "n": {"negato": "perche' si"}}},
    ]}), encoding="utf-8")
    problemi = "\n".join(forma(tmp_path))
    for atteso in (
        "pages_dir", "prompt_sistema", "families.concetto.redazione",
        "la famiglia entita non e' dichiarata", "vocabolario", "senza-casi",
        "sources.json", "s__t: manca «quando»", "s__t: manca cosa fare",
    ):
        assert atteso in problemi, atteso
    # Uno strumento negato non ha bisogno di istruzioni: non si chiama.
    assert "s__n" not in problemi


def test_senza_pack_json_non_e_un_pack(tmp_path):
    from app.pack import forma

    assert "manca pack.json" in forma(tmp_path)[0]


def test_il_comando_esce_con_errore_se_qualcosa_non_va(tmp_path, capsys):
    from app.pack import main

    assert main(["controlla", str(PACK)]) == 0
    assert "nessun problema" in capsys.readouterr().out
    assert main(["controlla", str(tmp_path)]) == 1


# ---------- l'aspetto del widget ----------

def test_i_colori_illeggibili_si_fermano_nel_pack():
    """Bianco su giallo chiaro si ferma qui, non sul telefono di chi legge."""
    from app.pack import controlla_aspetto

    assert controlla_aspetto({"colore": "#3a4f7a", "colore_testo": "#ffffff"}) == []
    illeggibile = controlla_aspetto({"colore": "#ffe680", "colore_testo": "#ffffff"})
    assert illeggibile and "contrasto" in illeggibile[0]
    assert controlla_aspetto({"colore": "blu"})[0].startswith("aspetto.colore")
    # Un colore solo non si confronta con niente: il widget usa il suo default.
    assert controlla_aspetto({"colore": "#3a4f7a"}) == []


def test_il_benvenuto_porta_l_aspetto_del_pack(client):
    risposta = client.get("/benvenuto", headers={"X-Installation-Token": TOKEN})
    assert risposta.status_code == 200
    aspetto = risposta.json()["aspetto"]
    assert set(aspetto) <= {"nome", "sottotitolo", "pulsante", "colore", "colore_testo"}
