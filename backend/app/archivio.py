"""Il pack in un archivio, e di nuovo in una cartella.

Un pack si prepara sul computer di chi lo cura e si installa su un server:
oggi i repository dei pack non hanno un remote, e un `.zip` non chiede ne'
git ne' un token sul server. Si fa con

    python -m backend.app.pack archivio <cartella-del-pack> [--fuori file.zip]

e si carica dalla prima configurazione del cruscotto.

Nell'archivio va tutto il pack, wiki e sorgenti comprese, e anche i file di
stato della sincronizzazione e della distillazione: senza, il server
rifarebbe da capo ogni sorgente, e la distillazione costa chiamate al
modello. Restano fuori la storia di git, i segreti e cio' che e' del
computer di chi lo cura.

Chi scompatta non si fida dell'archivio: un percorso che esce dalla
cartella, un collegamento simbolico o un archivio enorme si rifiutano, e un
pack che non passa il controllo di forma non prende il posto di quello che
c'e'.
"""
from __future__ import annotations

import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath

# Cio' che non va mai nell'archivio: la storia, i segreti, il computer di
# chi lo cura, e le risposte grezze delle distillazioni fallite (servono a
# capire un errore li', non a rispondere qui).
ESCLUSI_NOMI = {".git", "__pycache__", ".DS_Store", "fallite", ".pytest_cache", ".venv", "node_modules"}
ESCLUSI_FILE = {"workspace.json"}

# Limiti di chi scompatta: un pack vero sta molto sotto (perlconsulting e'
# 2,6 MB, gliobot qualche decina).
MASSIMO_BYTE = 500 * 1024 * 1024
MASSIMO_FILE = 50_000


# Il nome del pack, quando la cartella non lo dice: sul server il pack sta
# sempre in `/dati/pack`, e il nome vero e' quello della cartella
# dell'archivio, che chi scompatta scrive qui.
FILE_NOME = ".nome"
_NOME_VALIDO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def nome_pack(pack: Path) -> str:
    """Il nome del pack: quello scritto in `.nome` all'importazione, se
    c'e', altrimenti la cartella. Da' il nome al registro delle
    conversazioni, all'archivio e a cio' che si legge nel cruscotto."""
    try:
        scritto = (pack / FILE_NOME).read_text(encoding="utf-8").strip()
    except OSError:
        scritto = ""
    return scritto if _NOME_VALIDO.fullmatch(scritto) else pack.name


class ArchivioNonValido(ValueError):
    """L'archivio non e' un pack che si puo' installare."""


def _escluso(relativo: Path) -> bool:
    if any(parte in ESCLUSI_NOMI for parte in relativo.parts):
        return True
    nome = relativo.name
    return nome.startswith(".env") or nome in ESCLUSI_FILE or nome.endswith(".pyc")


def archivia(pack: Path, fuori: Path) -> list[str]:
    """Scrive l'archivio del pack in `fuori`. Restituisce i file messi
    dentro, relativi al pack. I file stanno sotto una cartella col nome del
    pack, come quando si scompatta a mano."""
    pack = pack.resolve()
    if not (pack / "pack.json").is_file():
        raise ArchivioNonValido(f"{pack} non e' un pack: manca pack.json")
    messi: list[str] = []
    fuori.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(fuori, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(pack.rglob("*")):
            relativo = p.relative_to(pack)
            if p.is_symlink() or not p.is_file() or _escluso(relativo):
                continue
            z.write(p, str(PurePosixPath(nome_pack(pack), *relativo.parts)))
            messi.append(relativo.as_posix())
    return messi


def _radice(nomi: list[str]) -> str:
    """Dove sta il pack nell'archivio: in radice, o in una sola cartella."""
    if "pack.json" in nomi:
        return ""
    cime = {n.split("/", 1)[0] for n in nomi}
    if len(cime) == 1:
        cima = cime.pop()
        if f"{cima}/pack.json" in nomi:
            return f"{cima}/"
    raise ArchivioNonValido(
        "nell'archivio non c'e' pack.json, ne' in radice ne' in una sola cartella"
    )


def _controlla_voci(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    voci = z.infolist()
    if len(voci) > MASSIMO_FILE:
        raise ArchivioNonValido(f"troppi file nell'archivio: {len(voci)}")
    if sum(v.file_size for v in voci) > MASSIMO_BYTE:
        raise ArchivioNonValido("l'archivio scompattato supera i 500 MB")
    for v in voci:
        percorso = PurePosixPath(v.filename)
        if percorso.is_absolute() or ".." in percorso.parts or "\\" in v.filename:
            raise ArchivioNonValido(f"un percorso esce dalla cartella: {v.filename}")
        if stat.S_ISLNK(v.external_attr >> 16):
            raise ArchivioNonValido(f"un collegamento simbolico non si scompatta: {v.filename}")
    return voci


def scompatta(archivio: Path, destinazione: Path) -> None:
    """Installa il pack dell'archivio in `destinazione`.

    Si scompatta accanto, si controlla la forma, e solo allora prende il
    posto di cio' che c'era: un archivio sbagliato non lascia un pack a
    meta'. Solleva `ArchivioNonValido` con il motivo.
    """
    from .pack import forma

    if not zipfile.is_zipfile(archivio):
        raise ArchivioNonValido("il file non e' un archivio .zip")
    destinazione = destinazione.resolve()
    nuovo = destinazione.with_name(f".{destinazione.name}.nuovo")
    vecchio = destinazione.with_name(f".{destinazione.name}.vecchio")
    for resto in (nuovo, vecchio):
        shutil.rmtree(resto, ignore_errors=True)
    try:
        with zipfile.ZipFile(archivio) as z:
            voci = _controlla_voci(z)
            radice = _radice([v.filename for v in voci])
            for v in voci:
                if v.is_dir() or not v.filename.startswith(radice):
                    continue
                relativo = Path(*PurePosixPath(v.filename[len(radice):]).parts)
                if _escluso(relativo):
                    continue
                file = nuovo / relativo
                file.parent.mkdir(parents=True, exist_ok=True)
                with z.open(v) as dentro, open(file, "wb") as fuori:
                    shutil.copyfileobj(dentro, fuori)
        # La cartella dell'archivio e' il nome del pack: sul server la
        # cartella e' sempre `pack`, e senza questo tutti i chatbot si
        # chiamerebbero cosi'.
        cima = radice.rstrip("/")
        if _NOME_VALIDO.fullmatch(cima) and cima != destinazione.name:
            (nuovo / FILE_NOME).write_text(cima + "\n", encoding="utf-8")
        problemi = forma(nuovo)
        if problemi:
            raise ArchivioNonValido("il pack non passa il controllo di forma: " + "; ".join(problemi))
        if destinazione.exists():
            destinazione.rename(vecchio)
        try:
            nuovo.rename(destinazione)
        except OSError:
            if vecchio.exists():
                vecchio.rename(destinazione)  # il pack di prima torna al suo posto
            raise
    except zipfile.BadZipFile as exc:
        raise ArchivioNonValido(f"l'archivio non si legge: {exc}") from exc
    finally:
        shutil.rmtree(nuovo, ignore_errors=True)
        shutil.rmtree(vecchio, ignore_errors=True)
