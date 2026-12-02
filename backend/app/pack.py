"""I controlli di un pack, e la prova che il motore non sa del suo dominio.

Tre controlli, eseguibili senza modello e senza rete:

- la **forma**: i file che il motore legge ci sono, i percorsi dichiarati
  esistono, ogni guardrail ha dei casi, ogni strumento dice quando chiederlo e
  cosa fare del suo risultato;
- il **vocabolario**: le parole che il pack dichiara come sue non compaiono
  nelle stringhe del motore. Si leggono le stringhe, non i commenti: i
  commenti raccontano perche' il codice e' cosi', spesso con un esempio vero
  di un dominio, mentre una stringa e' comportamento;
- il **peso** del prompt composto, che deve restare una frazione piccola del
  contesto del modello.

Li usano i test del motore (sul pack di esempio), le prove di ogni pack, e il
comando qui sotto; il cruscotto della Fase 10 li chiamera' quando si cambia un
pack.

    python -m backend.app.pack controlla [cartella-del-pack]
    python -m backend.app.pack archivio <cartella-del-pack> [--fuori file.zip]

`archivio` fa lo `.zip` da caricare nella prima configurazione di un server,
dopo il controllo di forma: un pack che non passa non si archivia.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .agent.prompts import GUARDRAIL_IN_CODA, system_message
from .wiki.config import CARATTERI_DOMANDA, DOMANDE_MASSIME, FORME_PULSANTE, WikiConfig

MOTORE = Path(__file__).resolve().parents[2]

# Il tetto del prompt composto, in token stimati (caratteri / 4). Il contesto
# e' 32.768 token e un turno nel caso peggiore ne usa 19.000: il prompt deve
# restarne una frazione piccola.
TETTO_PROMPT = 3_500


@dataclass(frozen=True)
class Trovata:
    """Una parola del vocabolario dentro il motore."""

    file: str
    riga: int
    parola: str
    testo: str

    def __str__(self) -> str:
        return f"{self.file}:{self.riga}: «{self.parola}» in {self.testo!r}"


# ---------- il vocabolario ----------

def vocabolario(pack: Path) -> tuple[str, ...]:
    """Le parole del dominio che il pack dichiara."""
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    return tuple(str(p).strip() for p in raw.get("vocabolario", []) if str(p).strip())


def _docstring(nodo: ast.AST) -> ast.Constant | None:
    corpo = getattr(nodo, "body", None)
    if corpo and isinstance(corpo[0], ast.Expr) and isinstance(corpo[0].value, ast.Constant):
        if isinstance(corpo[0].value.value, str):
            return corpo[0].value
    return None


def stringhe_del_motore(radice: Path = MOTORE) -> list[tuple[str, int, str]]:
    """Le stringhe del backend, docstring escluse, e le righe del widget che
    non sono commenti: cio' che il motore dice o fa, non cio' che racconta."""
    fuori: list[tuple[str, int, str]] = []
    for file in sorted((radice / "backend" / "app").rglob("*.py")):
        albero = ast.parse(file.read_text(encoding="utf-8"))
        docstring = {
            id(d) for nodo in ast.walk(albero)
            if isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and (d := _docstring(nodo)) is not None
        }
        for nodo in ast.walk(albero):
            if (
                isinstance(nodo, ast.Constant)
                and isinstance(nodo.value, str)
                and id(nodo) not in docstring
            ):
                fuori.append((str(file.relative_to(radice)), nodo.lineno, nodo.value))
    for file in sorted((radice / "widget" / "src").rglob("*.ts")):
        in_blocco = False
        for n, riga in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            pulita = riga.strip()
            if in_blocco:
                in_blocco = "*/" not in pulita
                continue
            if pulita.startswith("/*"):
                in_blocco = "*/" not in pulita
                continue
            if pulita.startswith(("//", "*")):
                continue
            # Un commento in fondo a una riga di codice non e' codice.
            codice = re.sub(r"\s//\s.*$", "", riga)
            fuori.append((str(file.relative_to(radice)), n, codice))
    return fuori


def vocabolario_nel_motore(parole: tuple[str, ...], radice: Path = MOTORE) -> list[Trovata]:
    """Dove il motore usa una parola del dominio. Vuoto e' la risposta giusta.

    Una parola si cerca all'inizio di una parola del testo e senza badare
    alle maiuscole: «sperimentazion» trova «sperimentazioni», «MGMT» trova
    «mgmt», e «nct» non trova «function».
    """
    if not parole:
        return []
    forme = [(p, re.compile(rf"\b{re.escape(p)}", re.IGNORECASE)) for p in parole]
    trovate = []
    for file, riga, testo in stringhe_del_motore(radice):
        for parola, forma in forme:
            m = forma.search(testo)
            if m:
                inizio = max(0, m.start() - 40)
                trovate.append(Trovata(file, riga, parola, testo[inizio : m.end() + 40]))
    return trovate


# ---------- la forma ----------

def forma(pack: Path) -> list[str]:
    """Cosa manca o non torna in un pack. Vuoto e' la risposta giusta."""
    problemi: list[str] = []
    file_pack = pack / "pack.json"
    if not file_pack.is_file():
        return [f"{pack} non e' un pack: manca pack.json"]
    try:
        raw = json.loads(file_pack.read_text(encoding="utf-8"))
        wiki = WikiConfig.load(file_pack)
    except (ValueError, KeyError) as exc:
        return [f"pack.json non si legge: {exc}"]

    def dichiarato(chiave: str, valore: str) -> None:
        if valore and not (pack / valore).exists():
            problemi.append(f"{chiave}: {valore} non esiste")

    for chiave in ("pages_dir", "index_file", "log_file", "schema_file", "map_file"):
        dichiarato(chiave, raw.get(chiave, ""))
    dichiarato("prompt_sistema", raw.get("prompt_sistema", ""))
    for chiave, valore in (raw.get("redazione") or {}).items():
        if not chiave.startswith("//") and chiave != "opera":
            dichiarato(f"redazione.{chiave}", valore)
    for nome, famiglia in (raw.get("families") or {}).items():
        dichiarato(f"families.{nome}.redazione", famiglia.get("redazione", ""))
    for tipo, famiglia in (raw.get("types") or {}).items():
        if famiglia not in (raw.get("families") or {}):
            problemi.append(f"types.{tipo}: la famiglia {famiglia} non e' dichiarata")

    lingue = raw.get("lingue") or {}
    parole = [c for c in (lingue.get("parole") or {}) if not c.startswith("//")]
    if parole and wiki.lingue.predefinita not in parole:
        problemi.append(
            f"lingue.predefinita: «{wiki.lingue.predefinita}» non ha le sue parole "
            f"in lingue.parole (ci sono {', '.join(parole)})"
        )

    if not vocabolario(pack):
        problemi.append("vocabolario: vuoto — senza, nessuno puo' provare che il motore non sa del dominio")

    from .agent.regole import CATALOGO, accese

    for nome, opzioni in accese(raw.get("guardrail") or {}):
        if nome not in CATALOGO:
            problemi.append(
                f"guardrail.comuni: «{nome}» non e' una regola comune "
                f"(sono {', '.join(CATALOGO)})"
            )
        rimanda = opzioni.get("rimanda") or {}
        if rimanda and not str(rimanda.get("url", "")).startswith("https://"):
            problemi.append(f"guardrail.comuni {nome}: la destinazione non e' un indirizzo https")
    for regola in (raw.get("guardrail") or {}).get("regole", []):
        nome = regola.get("nome", "?")
        if not str(regola.get("regola", "")).strip():
            problemi.append(f"guardrail {nome}: la regola e' vuota")
        if not regola.get("casi"):
            problemi.append(f"guardrail {nome}: nessun caso — sarebbe un'opinione scritta in un file")
        rimanda = regola.get("rimanda") or {}
        if rimanda and not str(rimanda.get("url", "")).startswith("https://"):
            problemi.append(f"guardrail {nome}: la destinazione non e' un indirizzo https")

    file_mcp = pack / "mcp_servers.json"
    if file_mcp.is_file():
        from .azioni import email as azione_email

        for voce in json.loads(file_mcp.read_text(encoding="utf-8")).get("servers", []):
            if azione_email.e_email(voce) and voce.get("enabled", True):
                problemi += azione_email.problemi(voce)

    file_sorgenti = pack / "sources.json"
    if not file_sorgenti.is_file():
        problemi.append("sources.json: manca, e il motore lo legge all'avvio")
    else:
        sorgenti = json.loads(file_sorgenti.read_text(encoding="utf-8"))
        if not str(sorgenti.get("site", "")).startswith("http"):
            problemi.append("sources.json: manca l'indirizzo del sito")
        dichiarato("sources.json output_dir", sorgenti.get("output_dir", ""))

    # Gli strumenti si guardano tutti, anche quelli dei server spenti: un
    # server si accende cambiando una riga, e la sua scheda deve essere gia'
    # pronta. Senza registro il bot risponde dalla sola wiki, e va bene.
    file_mcp = pack / "mcp_servers.json"
    if file_mcp.is_file():
        registro = json.loads(file_mcp.read_text(encoding="utf-8"))
        for server in registro.get("servers", []):
            if server.get("tipo") == "email":
                continue  # un'azione non ha risultato: la controlla azioni/email.py
            for tool, scheda in (server.get("tools") or {}).items():
                if scheda.get("negato"):
                    continue
                dove = f"{server.get('name', '?')}__{tool}"
                if not scheda.get("quando"):
                    problemi.append(f"strumento {dove}: manca «quando» chiederlo")
                if not str(scheda.get("dopo_il_risultato", "")).strip():
                    problemi.append(f"strumento {dove}: manca cosa fare «dopo_il_risultato»")

    problemi += controlla_aspetto(wiki.aspetto)
    problemi += controlla_domande(wiki.domande)

    if token_del_prompt(wiki) >= TETTO_PROMPT:
        problemi.append(
            f"il prompt composto pesa ~{token_del_prompt(wiki)} token, il tetto e' {TETTO_PROMPT}"
        )
    return problemi


# ---------- l'aspetto ----------

_ESADECIMALE = re.compile(r"^#[0-9a-fA-F]{6}$")
CONTRASTO_MINIMO = 4.5


def _luminanza(colore: str) -> float:
    """La luminanza relativa di un colore #rrggbb, come la definisce WCAG."""
    canali = []
    for i in (1, 3, 5):
        c = int(colore[i : i + 2], 16) / 255
        canali.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = canali
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrasto(a: str, b: str) -> float:
    chiaro, scuro = sorted((_luminanza(a), _luminanza(b)), reverse=True)
    return (chiaro + 0.05) / (scuro + 0.05)


def controlla_aspetto(aspetto: dict[str, str]) -> list[str]:
    """Colori leggibili prima che il pack vada online.

    Il widget mostra cio' che riceve: un testo bianco su un giallo chiaro si
    ferma qui, dove chi scrive il pack lo vede, non sul telefono di chi
    legge. La soglia e' WCAG AA per il testo normale.
    """
    problemi = []
    if "forma" in aspetto and aspetto["forma"] not in FORME_PULSANTE:
        problemi.append(
            f"aspetto.forma: «{aspetto['forma']}» non e' fra {', '.join(FORME_PULSANTE)}"
        )
    colori = {k: aspetto[k] for k in ("colore", "colore_testo") if k in aspetto}
    for k, v in colori.items():
        if not _ESADECIMALE.match(v):
            problemi.append(f"aspetto.{k}: {v} non e' un colore #rrggbb")
    if len(colori) == 2 and not problemi:
        rapporto = contrasto(colori["colore"], colori["colore_testo"])
        if rapporto < CONTRASTO_MINIMO:
            problemi.append(
                f"aspetto: {colori['colore_testo']} su {colori['colore']} ha contrasto "
                f"{rapporto:.1f}:1, ne serve almeno {CONTRASTO_MINIMO}:1"
            )
    return problemi


def controlla_domande(domande: tuple[str, ...]) -> list[str]:
    """Poche e brevi: sono bottoni in un pannello stretto, anche sul
    telefono."""
    problemi = []
    if len(domande) > DOMANDE_MASSIME:
        problemi.append(f"domande: sono {len(domande)}, al massimo {DOMANDE_MASSIME}")
    for d in domande:
        if len(d) > CARATTERI_DOMANDA:
            problemi.append(f"domande: «{d[:40]}…» supera {CARATTERI_DOMANDA} caratteri")
    if len({d.casefold() for d in domande}) < len(domande):
        problemi.append("domande: una domanda e' ripetuta")
    return problemi


# ---------- il peso ----------

def token_del_prompt(wiki: WikiConfig) -> int:
    """Il prompt di sistema e il riquadro dei guardrail in coda, che entrano
    in ogni turno: caratteri / 4."""
    sistema = system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    coda = GUARDRAIL_IN_CODA.format(regole=wiki.guardrail_coda) if wiki.guardrail_coda else ""
    return (len(sistema) + len(coda)) // 4


# ---------- il comando ----------

def _archivio(argv: list[str]) -> int:
    from .archivio import archivia, nome_pack

    if not argv:
        print(__doc__)
        return 2
    pack = Path(argv[0]).resolve()
    fuori = Path(argv[argv.index("--fuori") + 1]) if "--fuori" in argv[:-1] else Path(f"{nome_pack(pack)}.zip")
    problemi = forma(pack)
    if problemi:
        for p in problemi:
            print(f"  forma: {p}")
        print("Il pack non passa il controllo di forma: nessun archivio.")
        return 1
    messi = archivia(pack, fuori)
    peso = fuori.stat().st_size / (1024 * 1024)
    print(f"{fuori.resolve()}: {len(messi)} file, {peso:.1f} MB")
    print("Si carica dalla prima configurazione del cruscotto, sul server.")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "archivio":
        return _archivio(argv[1:])
    if not argv or argv[0] != "controlla":
        print(__doc__)
        return 2
    if len(argv) > 1:
        pack = Path(argv[1]).resolve()
    else:
        from .config import settings

        pack = settings().pack_path
    problemi = forma(pack)
    trovate = vocabolario_nel_motore(vocabolario(pack)) if (pack / "pack.json").is_file() else []
    print(f"pack: {pack}")
    try:
        peso = token_del_prompt(WikiConfig.load(pack / "pack.json"))
        print(f"prompt composto: ~{peso} token (tetto {TETTO_PROMPT})")
    except (OSError, ValueError, KeyError):
        pass  # lo dice gia' la forma
    for p in problemi:
        print(f"  forma: {p}")
    for t in trovate:
        print(f"  vocabolario nel motore: {t}")
    if not problemi and not trovate:
        print("  nessun problema")
    # Gli avvisi non fermano il pack: un chatbot in prova risponde anche
    # senza. Si dicono, da fare prima di pubblicare.
    try:
        from .avvisi import mancanti
        from .config import settings

        for m in mancanti(WikiConfig.load(pack / "pack.json"), settings()):
            print(f"  prima di pubblicare: {m.testo}")
    except (OSError, ValueError, KeyError):
        pass
    return 1 if problemi or trovate else 0


if __name__ == "__main__":
    raise SystemExit(main())
