"""Il pack in un archivio, e di nuovo in una cartella: andata, ritorno, e cio'
che chi scompatta non deve accettare."""
from __future__ import annotations

import shutil
import stat
import zipfile

import pytest

from app import pack as comando
from app.archivio import ArchivioNonValido, archivia, nome_pack, scompatta
from tests.pacco import PACK


def _file(cartella):
    return sorted(p.relative_to(cartella).as_posix() for p in cartella.rglob("*") if p.is_file())


@pytest.fixture
def pack(tmp_path):
    copia = tmp_path / "pack-prova"
    shutil.copytree(PACK, copia)
    # Cio' che non deve viaggiare, e lo stato che invece deve.
    (copia / ".git").mkdir()
    (copia / ".git" / "config").write_text("[core]")
    (copia / ".env").write_text("SEGRETO=1")
    (copia / "wiki" / "fallite").mkdir()
    (copia / "wiki" / "fallite" / "x.txt").write_text("risposta grezza")
    (copia / "wiki" / ".ingest_state.json").write_text("{}")
    return copia


def test_andata_e_ritorno(pack, tmp_path):
    zip_ = tmp_path / "pack.zip"
    messi = archivia(pack, zip_)
    assert ".ingest_state.json" in " ".join(messi)            # lo stato viaggia
    assert not any(m.startswith((".git", ".env")) or "fallite" in m for m in messi)
    with zipfile.ZipFile(zip_) as z:
        assert all(n.startswith("pack-prova/") for n in z.namelist())

    dest = tmp_path / "dati" / "pack"
    dest.parent.mkdir()
    scompatta(zip_, dest)
    attesi = [f for f in _file(pack) if not f.startswith((".git/", ".env")) and "fallite" not in f]
    assert _file(dest) == [".nome"] + attesi
    assert (dest / "pack.json").read_bytes() == (pack / "pack.json").read_bytes()


def test_sul_server_il_pack_tiene_il_suo_nome(pack, tmp_path):
    """Sul server la cartella e' sempre `pack`: il nome viene dall'archivio,
    e torna uguale quando si riscarica."""
    zip_ = tmp_path / "pack.zip"
    archivia(pack, zip_)
    dest = tmp_path / "dati" / "pack"
    dest.parent.mkdir()
    scompatta(zip_, dest)
    assert nome_pack(dest) == "pack-prova"
    assert nome_pack(pack) == "pack-prova"                    # sul computer: la cartella

    di_nuovo = tmp_path / "di-nuovo.zip"
    archivia(dest, di_nuovo)
    with zipfile.ZipFile(di_nuovo) as z:
        assert all(n.startswith("pack-prova/") for n in z.namelist())


def test_un_nome_strano_non_si_usa(tmp_path):
    (tmp_path / "pack").mkdir()
    (tmp_path / "pack" / ".nome").write_text("../fuori\n")
    assert nome_pack(tmp_path / "pack") == "pack"


def test_un_pack_in_radice_si_accetta_e_sostituisce_quello_di_prima(pack, tmp_path):
    zip_ = tmp_path / "radice.zip"
    with zipfile.ZipFile(zip_, "w") as z:
        for f in _file(pack):
            if not f.startswith((".git/", ".env")):
                z.write(pack / f, f)
    dest = tmp_path / "pack"
    dest.mkdir()
    (dest / "vecchio.txt").write_text("di prima")
    scompatta(zip_, dest)
    assert (dest / "pack.json").is_file() and not (dest / "vecchio.txt").exists()
    assert not list(tmp_path.glob(".pack.*"))                  # niente avanzi


def _zip_con(tmp_path, voci: dict[str, str], link: str | None = None):
    zip_ = tmp_path / "cattivo.zip"
    with zipfile.ZipFile(zip_, "w") as z:
        for nome, testo in voci.items():
            z.writestr(nome, testo)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/etc/passwd")
    return zip_


@pytest.mark.parametrize("voci, link, motivo", [
    ({"pack.json": "{}", "../fuori.txt": "x"}, None, "esce dalla cartella"),
    ({"/assoluto/pack.json": "{}"}, None, "esce dalla cartella"),
    ({"pack.json": "{}"}, "collegamento", "collegamento simbolico"),
    ({"a/qualcosa.md": "x", "b/altro.md": "y"}, None, "non c'e' pack.json"),
])
def test_un_archivio_cattivo_non_tocca_il_pack(tmp_path, voci, link, motivo):
    dest = tmp_path / "pack"
    shutil.copytree(PACK, dest)
    prima = _file(dest)
    with pytest.raises(ArchivioNonValido, match=motivo):
        scompatta(_zip_con(tmp_path, voci, link), dest)
    assert _file(dest) == prima
    assert not (tmp_path / "fuori.txt").exists()


def test_un_pack_che_non_passa_la_forma_non_si_installa(pack, tmp_path):
    (pack / "pack.json").write_text("{ non e' json")
    zip_ = tmp_path / "rotto.zip"
    archivia(pack, zip_)
    dest = tmp_path / "pack"
    with pytest.raises(ArchivioNonValido, match="controllo di forma"):
        scompatta(zip_, dest)
    assert not dest.exists()


def test_un_file_che_non_e_uno_zip(tmp_path):
    finto = tmp_path / "pack.zip"
    finto.write_text("non sono uno zip")
    with pytest.raises(ArchivioNonValido, match="non e' un archivio"):
        scompatta(finto, tmp_path / "pack")


def test_il_comando_archivia_solo_un_pack_in_forma(pack, tmp_path, capsys):
    fuori = tmp_path / "uscita" / "p.zip"
    assert comando.main(["archivio", str(pack), "--fuori", str(fuori)]) == 0
    assert fuori.is_file() and "file" in capsys.readouterr().out
    (pack / "pack.json").write_text("{ rotto")
    assert comando.main(["archivio", str(pack), "--fuori", str(tmp_path / "no.zip")]) == 1
    assert not (tmp_path / "no.zip").exists()
