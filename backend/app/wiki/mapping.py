"""Mappatura: quali pagine deve avere la wiki.

Risponde a «quali pagine devono esistere», non a «cosa ci va dentro». Il
contenuto lo decide l'ingest, una fonte per volta, fondendola con quello che
la wiki gia' contiene.

Serve a un problema preciso: su una wiki vuota la prima fonte letta detterebbe
da sola la tassonomia, e tutte le altre si adatterebbero a una struttura decisa
da un articolo.

Procede a lotti perche' 266 viste condensate non entrano in 32k di contesto. Il
vocabolario gia' deciso viaggia con ogni lotto, cosi' le voci non si duplicano.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..sources.store import SourceStore
from .config import WikiConfig
import unicodedata

RIGA_VOCE = re.compile(r"^\s*-\s*([a-z0-9][a-z0-9-]*)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(.+?)\s*$")
PAROLE_VISTA = 70


@dataclass(frozen=True)
class Voce:
    slug: str
    tipo: str
    nome: str
    descrizione: str

    def riga(self) -> str:
        return f"- {self.slug} | {self.tipo} | {self.nome} | {self.descrizione}"


def _normalizza_parole(testo: str) -> list[str]:
    piatto = unicodedata.normalize("NFKD", testo.lower())
    piatto = "".join(c for c in piatto if not unicodedata.combining(c))
    return [p for p in re.split(r"[^a-z0-9]+", piatto) if p]


def _chiave(testo: str) -> str:
    piatto = unicodedata.normalize("NFKD", testo.lower())
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in piatto if not unicodedata.combining(c)))


def deduplica(voci: list[Voce]) -> list[Voce]:
    """Toglie i doppioni per slug e per nome normalizzato.

    Lo fa il codice e non il modello: chiedere a un LLM di ricordare cosa ha
    gia' proposto lo rende conservativo, e smette di proporre.
    """
    tenute: list[Voce] = []
    visti_slug: set[str] = set()
    visti_nome: set[str] = set()
    for voce in voci:
        nome = _chiave(voce.nome)
        if voce.slug in visti_slug or nome in visti_nome:
            continue
        visti_slug.add(voce.slug)
        visti_nome.add(nome)
        tenute.append(voce)
    return tenute


def vista_condensata(store: SourceStore, path: Path) -> str:
    """Titolo, data, categorie, apertura e intestazioni interne.

    Basta a capire di cosa parla un articolo senza leggerlo per intero: la
    mappatura decide un vocabolario, non scrive contenuto.
    """
    dati = store.read_frontmatter(path) or {}
    corpo = store.body(path)
    intestazioni = re.findall(r"^## +(.+)$", corpo, re.MULTILINE)[:6]
    testo = re.sub(r"^#.*$", "", corpo, flags=re.MULTILINE)
    apertura = " ".join(testo.split()[:PAROLE_VISTA])

    righe = [
        f"### {path.stem}",
        f"titolo: {dati.get('titolo', '')}",
        f"data: {dati.get('pubblicato', '')} | categorie: {', '.join(dati.get('categorie', []))}",
    ]
    if intestazioni:
        righe.append("sezioni: " + " / ".join(intestazioni))
    righe.append(apertura)
    return "\n".join(righe)


def parse_voci(risposta: str, tipi_ammessi: set[str]) -> tuple[list[Voce], list[str]]:
    voci: list[Voce] = []
    scarti: list[str] = []
    for riga in risposta.splitlines():
        if not riga.strip() or riga.strip().upper() == "NESSUNA":
            continue
        match = RIGA_VOCE.match(riga)
        if not match:
            if riga.strip().startswith("-"):
                scarti.append(riga.strip()[:80])
            continue
        slug, tipo, nome, descrizione = (g.strip() for g in match.groups())
        if tipo not in tipi_ammessi:
            scarti.append(f"{slug}: tipo non ammesso «{tipo}»")
            continue
        voci.append(Voce(slug, tipo, nome, descrizione))
    return voci, scarti


def render_mappa(voci: list[Voce], sorgenti: int) -> str:
    per_tipo: dict[str, list[Voce]] = {}
    for voce in sorted(voci, key=lambda v: v.slug):
        per_tipo.setdefault(voce.tipo, []).append(voce)

    righe = [
        "# Mappa della wiki",
        "",
        "Le pagine che la wiki deve avere, proposte leggendo le sorgenti.",
        "**Questo file e' modificabile a mano**: e' il momento in cui si corregge",
        "l'articolazione, prima che venga scritta una sola riga di contenuto.",
        "",
        "Il contenuto NON e' deciso qui. Lo decide l'ingest, una fonte per volta.",
        "",
        f"Voci: {len(voci)}   Sorgenti esaminate: {sorgenti}",
        "",
    ]
    for tipo in sorted(per_tipo):
        righe += [f"## {tipo}", ""]
        righe += [voce.riga() for voce in per_tipo[tipo]]
        righe.append("")
    return "\n".join(righe)


def leggi_mappa(config: WikiConfig, tipi_ammessi: set[str]) -> list[Voce]:
    if not config.map_file.exists():
        return []
    voci, _ = parse_voci(config.map_file.read_text(encoding="utf-8"), tipi_ammessi)
    return voci


def revisiona(voci: list[Voce], config: WikiConfig) -> dict[str, list[str]]:
    """Prepara a una persona la lista di cio' che va guardato.

    Non corregge: segnala. La correzione della mappa e' un giudizio di dominio,
    e un modello che tenta di darlo su centinaia di voci insieme degenera —
    provato sul campo, con esito peggiore del punto di partenza.
    """
    from difflib import SequenceMatcher

    trovati: dict[str, list[str]] = {
        "possibili doppioni": [],
        "tipo forse sbagliato": [],
        "nome che porta la cornice dell'articolo": [],
        "voci fondamentali assenti": [],
    }

    def distintivo(nome: str) -> str:
        # Confrontare i nomi interi fa apparire doppioni «Diagnosi del
        # glioblastoma» e «Prognosi del glioblastoma»: il suffisso condiviso
        # pesa piu' della parola che le distingue. Si confronta cio' che resta.
        parole = [p for p in _normalizza_parole(nome) if p not in config.parole_comuni]
        return "".join(parole) or _chiave(nome)

    chiavi = [(v, distintivo(v.nome)) for v in voci]
    for i, (voce_a, chiave_a) in enumerate(chiavi):
        for voce_b, chiave_b in chiavi[i + 1 :]:
            somiglianza = SequenceMatcher(None, chiave_a, chiave_b).ratio()
            # Uno slug prefisso dell'altro e' quasi sempre lo stesso argomento
            # visto due volte: immunoterapia e immunoterapia-cancro. Bastava la
            # prima parola in comune e si segnalavano 51 coppie, fra cui
            # "accesso alle cure" e "accesso alla terapia": un rapporto pieno di
            # falsi positivi insegna a ignorarlo.
            uno_dentro_laltro = (
                voce_a.slug.startswith(voce_b.slug + "-")
                or voce_b.slug.startswith(voce_a.slug + "-")
                # Anche sui nomi: «Radioterapia» e «Radioterapia standard»
                # restavano appena sotto la soglia di somiglianza, e con slug
                # in due lingue diverse nulla li avvicinava.
                or chiave_a.startswith(chiave_b)
                or chiave_b.startswith(chiave_a)
            )
            if somiglianza >= config.soglia_somiglianza or uno_dentro_laltro:
                trovati["possibili doppioni"].append(
                    f"{voce_a.slug} / {voce_b.slug}  ({somiglianza:.0%})  «{voce_a.nome[:40]}»"
                )

    for voce in voci:
        testo = f"{voce.nome} {voce.slug}".lower()
        for tipo_atteso, indizi in config.indizi_tipo.items():
            if voce.tipo != tipo_atteso and any(i in testo for i in indizi):
                trovati["tipo forse sbagliato"].append(
                    f"{voce.slug}: e' {voce.tipo}, sembra {tipo_atteso} — «{voce.nome[:45]}»"
                )
                break
        if len(voce.nome) > config.nome_max_caratteri:
            trovati["nome che porta la cornice dell'articolo"].append(
                f"{voce.slug}: «{voce.nome}»"
            )

    tutto = " ".join(f"{v.slug} {v.nome}".lower() for v in voci)
    for attesa in config.voci_attese:
        if attesa.lower() not in tutto:
            trovati["voci fondamentali assenti"].append(attesa)

    return {k: v for k, v in trovati.items() if v}


def controlla_mappa(voci: list[Voce]) -> list[str]:
    problemi: list[str] = []
    visti: dict[str, Voce] = {}
    for voce in voci:
        if voce.slug in visti:
            problemi.append(f"slug ripetuto: {voce.slug}")
        visti[voce.slug] = voce
        if not voce.descrizione:
            problemi.append(f"{voce.slug}: manca la descrizione")
    return problemi


# ---------- consolidamento ----------

UNISCI = re.compile(r"^\s*UNISCI\s+([a-z0-9-]+)\s*->\s*([a-z0-9-]+)\s*$", re.I)
TIPO = re.compile(r"^\s*TIPO\s+([a-z0-9-]+)\s*->\s*(\S+)\s*$", re.I)
NOME = re.compile(r"^\s*NOME\s+([a-z0-9-]+)\s*->\s*(.+?)\s*$", re.I)
AGGIUNGI = re.compile(r"^\s*AGGIUNGI\s+(.+)$", re.I)


def applica_correzioni(
    voci: list[Voce], risposta: str, tipi_ammessi: set[str]
) -> tuple[list[Voce], list[str], list[str]]:
    """Applica le correzioni proposte, senza mai riscrivere la mappa.

    Chiedere a un modello di riprodurre 173 righe fedelmente e' chiedergli di
    perderne qualcuna. Le correzioni sono poche, verificabili una per una, e
    quelle che non si riferiscono a voci esistenti vengono scartate invece di
    creare voci fantasma.
    """
    per_slug = {v.slug: v for v in voci}
    applicate: list[str] = []
    scarti: list[str] = []

    for riga in risposta.splitlines():
        if not riga.strip() or riga.strip().upper() == "NESSUNA":
            continue

        if (match := UNISCI.match(riga)):
            da, a = match.group(1), match.group(2)
            if da not in per_slug or a not in per_slug or da == a:
                scarti.append(f"UNISCI {da} -> {a}: slug inesistente")
                continue
            del per_slug[da]
            applicate.append(f"unite: {da} -> {a}")
            continue

        if (match := TIPO.match(riga)):
            slug, tipo = match.group(1), match.group(2)
            if slug not in per_slug:
                scarti.append(f"TIPO {slug}: slug inesistente")
            elif tipo not in tipi_ammessi:
                scarti.append(f"TIPO {slug}: tipo non ammesso «{tipo}»")
            else:
                vecchio = per_slug[slug]
                per_slug[slug] = Voce(slug, tipo, vecchio.nome, vecchio.descrizione)
                applicate.append(f"tipo: {slug} {vecchio.tipo} -> {tipo}")
            continue

        if (match := NOME.match(riga)):
            slug, nome = match.group(1), match.group(2)
            if slug not in per_slug:
                scarti.append(f"NOME {slug}: slug inesistente")
            else:
                vecchio = per_slug[slug]
                per_slug[slug] = Voce(slug, vecchio.tipo, nome, vecchio.descrizione)
                applicate.append(f"nome: {slug} -> {nome}")
            continue

        if (match := AGGIUNGI.match(riga)):
            nuove, rifiutate = parse_voci(f"- {match.group(1)}", tipi_ammessi)
            scarti.extend(rifiutate)
            for voce in nuove:
                if voce.slug in per_slug:
                    scarti.append(f"AGGIUNGI {voce.slug}: esiste gia'")
                else:
                    per_slug[voce.slug] = voce
                    applicate.append(f"aggiunta: {voce.slug} [{voce.tipo}]")
            continue

        scarti.append(f"riga non riconosciuta: {riga.strip()[:60]}")

    return list(per_slug.values()), applicate, scarti


from difflib import SequenceMatcher  # noqa: E402

VIDEOCONFERENZA = re.compile(r"^(?:video ?conferenza|webinar)\s*[«\"“']?", re.IGNORECASE)


def _slugifica(testo: str) -> str:
    return "-".join(_normalizza_parole(testo))[:60].strip("-")


def mappa_racconti(
    righe: list[tuple[object, dict]],
    tipo: str,
    soglia: float,
    riservati: set[str] | None = None,
    fondi: bool = True,
) -> tuple[list[Voce], list[tuple[str, str]], dict[str, str]]:
    """Costruisce le voci per testimonianze e istituzionali, senza modello.

    Qui la mappatura non e' un giudizio: una storia e' la sua pagina. Fondere
    due racconti di due persone sarebbe sbagliato, e chiedere a un modello di
    stabilirlo sarebbe chiedergli di sbagliare. L'unico caso che va fuso e' la
    stessa storia pubblicata due volte — tipicamente l'articolo e la
    videoconferenza che lo riprende.

    Il confronto si fa su cio' che distingue un racconto dall'altro, cioe' il
    nome della persona: «La Storia di Ada e del suo Glioblastoma» e «La Storia
    di Gianluca e del suo Glioblastoma» sono identiche per sette parole su
    otto, e confrontarle intere le fa apparire la stessa storia. Le parole
    della cornice si ricavano da questo stesso lotto invece di indovinarle: e'
    la cornice a ripetersi, per definizione.
    """
    titoli = [
        (
            str(dati.get("slug", getattr(path, "stem", ""))),
            str(dati.get("titolo", "")),
        )
        for path, dati in righe
    ]
    parole_per_titolo = [
        set(_normalizza_parole(VIDEOCONFERENZA.sub("", titolo)))
        for _, titolo in titoli
    ]
    frequenza: dict[str, int] = {}
    for parole in parole_per_titolo:
        for parola in parole:
            frequenza[parola] = frequenza.get(parola, 0) + 1
    soglia_cornice = max(2, len(titoli) // 4)

    voci: list[Voce] = []
    fusi: list[tuple[str, str]] = []
    pagina_per_sorgente: dict[str, str] = {}
    visti: list[tuple[str, str]] = []  # (chiave distintiva, slug scelto)
    presi = set(riservati or ())

    for (sorgente, titolo), _ in zip(titoli, parole_per_titolo):
        parole = _normalizza_parole(VIDEOCONFERENZA.sub("", titolo))
        distintive = [p for p in parole if frequenza.get(p, 0) < soglia_cornice]
        # L'ordine delle parole in un titolo non fa identita'.
        chiave = "".join(sorted(distintive)) or "".join(sorted(parole))

        # Per un periodico la fusione non ha mai senso: ogni numero e' un
        # numero. Senza questo, «terzo bimestre 2023» finiva dentro «terzo
        # bimestre 2024» — le parole della cornice si ripetono in tutti e
        # quaranta, e cio' che resta a distinguerli e' solo l'anno.
        gemello = next(
            (s for k, s in visti
             if SequenceMatcher(None, chiave, k).ratio() >= soglia),
            None,
        ) if fondi else None
        if gemello:
            # Stessa storia, due pubblicazioni: la seconda fonte si fonde
            # nella pagina della prima, che e' il comportamento normale
            # dell'ingest.
            fusi.append((sorgente, gemello))
            pagina_per_sorgente[sorgente] = gemello
            continue

        # Il nome della pagina viene dal titolo, non dallo slug della
        # sorgente: la pagina istituzionale che sta su /gliobot/ si intitola
        # «Servizi Online», ed e' quello il suo nome — oltre a non doversi
        # scontrare con la pagina «gliobot» che la wiki gia' ha.
        slug = _slugifica(titolo) or sorgente
        if slug in presi:
            # Accorciare un titolo puo' togliere proprio cio' che distingue un
            # documento dall'altro: fra «...nel primo bimestre 2021» e
            # «...2022» il taglio cade sull'anno. Lo slug della sorgente e'
            # unico per costruzione, e usarlo e' piu' semplice che inventare
            # un suffisso — quello di prima riattaccava la sorgente e
            # ritagliava, ottenendo lo stesso slug per tutti e perdendo i
            # numeri oltre il secondo.
            slug = sorgente
        while slug in presi:
            slug += "-bis"
        presi.add(slug)

        visti.append((chiave, slug))
        pagina_per_sorgente[sorgente] = slug
        voci.append(Voce(slug=slug, tipo=tipo, nome=titolo, descrizione=""))

    return voci, fusi, pagina_per_sorgente
