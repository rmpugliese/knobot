"""I prompt del turno, per il cruscotto: quali sono, da dove vengono, e come
si cambiano quelli del pack.

Quelli del motore si leggono soltanto: sono codice, e cambiarli da
un'interfaccia li farebbe divergere dalla storia del repository. Quelli del
pack sono file del pack: si riscrive il file, e il repository del pack
registra la modifica.

Un salvataggio passa dal controllo di forma del pack (`pack.forma`), che
comprende il peso del prompt rispetto al tetto. Se il testo nuovo porta un
problema che prima non c'era, il file torna com'era e il problema si mostra.
"""
from __future__ import annotations

import dataclasses
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..agent import prompts as P
from ..agent import regole as R
from ..pack import TETTO_PROMPT, forma, token_del_prompt
from ..wiki.config import WikiConfig

MOTORE = "motore"
PACK = "pack"
FILE_MOTORE = "backend/app/agent/prompts.py"


@dataclass(frozen=True)
class Voce:
    """Un prompt come lo mostra il cruscotto."""

    id: str
    titolo: str           # il ruolo: «Regola», «Quando usare lo strumento»
    origine: str          # MOTORE o PACK
    dove: str             # il file, e dentro il file dove
    momento: str          # in che punto del passo arriva al modello
    testo: str
    passo: str = ""       # il passo del turno, uno di PASSI
    etichetta: str = ""   # il nome che gli ha dato il pack, se ne ha uno
    # Solo per le regole comuni: «accesa», «spenta», o «sostituita» da una
    # regola del pack con lo stesso nome.
    stato: str = ""

    @property
    def modificabile(self) -> bool:
        return self.origine == PACK


class NonSalvato(Exception):
    """Il testo nuovo non passa il controllo del pack: il file e' tornato com'era."""

    def __init__(self, problemi: list[str]) -> None:
        super().__init__("; ".join(problemi))
        self.problemi = problemi


# ---------- l'elenco ----------

@dataclass(frozen=True)
class Passo:
    id: str
    titolo: str
    sotto: str            # tre o quattro parole, nel grafico
    spiega: str           # cosa succede, sopra i suoi prompt


# I passi del turno, nell'ordine: il grafico in cima alla pagina dei prompt.
PASSI = (
    Passo("traduzione", "Traduzione", "solo se serve",
          "Se la domanda è in un'altra lingua, una chiamata corta la traduce: "
          "la ricerca nella wiki si fa nella sua lingua."),
    Passo("scelta", "Scelta", "quale strumento?",
          "Una chiamata a parte: il modello legge la domanda e l'elenco degli "
          "strumenti, e dice solo quale serve, o nessuno."),
    Passo("dati", "Dati", "pagine o risultato",
          "Senza strumento si cercano le pagine della wiki; con uno strumento lo "
          "si chiama e il suo risultato, ridotto, prende il posto delle pagine."),
    Passo("risposta", "Risposta", "la scrive il modello",
          "Il modello riceve il prompt di sistema, i dati e la domanda, e scrive "
          "la risposta. Le regole «in coda» arrivano dopo la domanda, per ultime."),
    Passo("verifica", "Verifica", "le fonti citate",
          "Il codice controlla che ogni collegamento citato sia fra quelli "
          "consegnati al modello. Nessun prompt: è un controllo, non una domanda."),
    Passo("correzione", "Correzione", "solo se scartata",
          "Se la verifica scarta la risposta, si chiede di correggerla una volta. "
          "Se è scartata di nuovo, chi scrive legge il ripiego."),
)
ID_PASSI = tuple(p.id for p in PASSI)

# Separa le voci di «quando» nella casella di testo: una riga vuota.
SEPARATORE_QUANDO = "\n\n"


def _raw(file: Path) -> dict[str, Any]:
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def _file_sistema(pack: Path) -> Path:
    return pack / (_raw(pack / "pack.json").get("prompt_sistema") or "prompts/sistema.md")


def _schede(servers: list[dict[str, Any]]):
    for server in servers:
        nome = server.get("name", "?")
        for tool, scheda in (server.get("tools") or {}).items():
            if not scheda.get("negato"):
                yield nome, tool, scheda


def elenco(pack: Path) -> list[Voce]:
    """Tutti i prompt, passo per passo, nell'ordine in cui il turno li usa."""
    raw = _raw(pack / "pack.json")
    mcp = _raw(pack / "mcp_servers.json")
    file_sistema = _file_sistema(pack)
    servers = [s for s in mcp.get("servers", []) if s.get("enabled", True)]
    guardrail = raw.get("guardrail") or {}
    regole = guardrail.get("regole", [])
    # Tutte quelle che arrivano al modello, comuni comprese: decidono quali
    # cornici del motore compaiono.
    tutte = R.regole(guardrail)
    voci: list[Voce] = []

    # La traduzione.
    voci.append(Voce(
        "motore-traduci", "Traduci la domanda", MOTORE, f"{FILE_MOTORE} · TRADUCI",
        "Una chiamata corta, prima di cercare.", P.TRADUCI, "traduzione",
    ))

    # La scelta.
    if servers:
        voci.append(Voce(
            "motore-scelta", "Quale strumento serve?", MOTORE, f"{FILE_MOTORE} · SCEGLI_STRUMENTO",
            "La domanda della chiamata; sotto, l'elenco degli strumenti.",
            P.SCEGLI_STRUMENTO, "scelta",
        ))
    for nome, tool, scheda in _schede(servers):
        voci.append(Voce(
            f"quando:{nome}:{tool}", "Quando usare lo strumento", PACK,
            f"mcp_servers.json · {nome} · tools.{tool}.quando",
            "Sotto il nome dello strumento, nell'elenco. Una situazione per paragrafo.",
            SEPARATORE_QUANDO.join(scheda.get("quando") or ()), "scelta", tool,
        ))

    # I dati.
    voci.append(Voce(
        "motore-contesto", "Le pagine e la domanda", MOTORE, f"{FILE_MOTORE} · CONTESTO",
        "Senza strumento: le pagine trovate, poi la domanda.", P.CONTESTO, "dati",
    ))
    if servers:
        voci += [
            Voce(
                "motore-solo-strumento", "La domanda per lo strumento", MOTORE,
                f"{FILE_MOTORE} · SOLO_STRUMENTO",
                "Con uno strumento: al posto delle pagine.", P.SOLO_STRUMENTO, "dati",
            ),
            Voce(
                "motore-esito", "La cornice del risultato", MOTORE,
                f"{FILE_MOTORE} · ESITO_STRUMENTO_IN_CONTESTO e ESITO_STRUMENTO",
                "Intorno al risultato ridotto dello strumento.",
                P.ESITO_STRUMENTO_IN_CONTESTO + "\n" + P.ESITO_STRUMENTO, "dati",
            ),
            Voce(
                "motore-muto", "Lo strumento non risponde", MOTORE, f"{FILE_MOTORE} · STRUMENTO_MUTO",
                "Al posto del risultato, se lo strumento non risponde.", P.STRUMENTO_MUTO, "dati",
            ),
        ]
        for nome, tool, scheda in _schede([s for s in servers if s.get("tipo") != "email"]):
            voci.append(Voce(
                f"dopo:{nome}:{tool}", "Cosa fare del risultato", PACK,
                f"mcp_servers.json · {nome} · tools.{tool}.dopo_il_risultato",
                "Dopo il risultato di questo strumento, prima della domanda.",
                str(scheda.get("dopo_il_risultato", "")), "dati", tool,
            ))

    # La risposta: il prompt di sistema, poi le regole, poi la coda.
    voci += [
        Voce(
            "sistema", "Chi è l'assistente", PACK, str(file_sistema.relative_to(pack)),
            "All'inizio del prompt di sistema.",
            file_sistema.read_text(encoding="utf-8") if file_sistema.is_file() else "",
            "risposta",
        ),
        Voce(
            "motore-sistema", "Come si lavora", MOTORE, f"{FILE_MOTORE} · SYSTEM",
            "Nel prompt di sistema, subito dopo: come si cerca, come si cita.",
            P.SYSTEM, "risposta",
        ),
    ]
    if any(not r.get("in_coda") for r in tutte):
        voci.append(Voce(
            "motore-guardrail", "La cornice delle regole", MOTORE, f"{FILE_MOTORE} · GUARDRAIL",
            "Nel prompt di sistema; {regole} sono le regole del chatbot.",
            P.GUARDRAIL, "risposta",
        ))
    for i, regola in enumerate(regole):
        if not regola.get("in_coda"):
            voci.append(Voce(
                f"guardrail-{i}", "Regola", PACK, f"pack.json · guardrail.regole[{i}].regola",
                "Nel prompt di sistema, dopo «Come si lavora».",
                str(regola.get("regola", "")), "risposta", str(regola.get("nome", i)),
            ))
    if any(r.get("rimanda") for r in tutte):
        voci.append(Voce(
            "motore-destinazioni", "I collegamenti delle regole", MOTORE,
            f"{FILE_MOTORE} · DESTINAZIONI",
            "Se una regola rimanda a un indirizzo: il collegamento già scritto.",
            P.DESTINAZIONI, "risposta",
        ))
    accese = {n for n, _ in R.accese(guardrail)}
    proprie = {r.get("nome") for r in regole}
    for comune in R.CATALOGO.values():
        opzioni = next((o for n, o in R.accese(guardrail) if n == comune.nome), {})
        stato = (
            "sostituita" if comune.nome in proprie
            else "accesa" if comune.nome in accese else "spenta"
        )
        voci.append(Voce(
            f"comune:{comune.nome}", f"Regola comune: {comune.titolo.lower()}", MOTORE,
            f"backend/app/agent/regole.py · {comune.nome.upper()}",
            ("Dopo la domanda, per ultima, se accesa." if comune.in_coda
             else "Nel prompt di sistema, se accesa.")
            + " Si accende per il tuo chatbot in pack.json · guardrail.comuni.",
            comune.regola(opzioni.get("rimanda")), "risposta", comune.nome, stato,
        ))
    voci.append(Voce(
        "motore-lingua", "Rispondi nella lingua della domanda", MOTORE,
        f"{FILE_MOTORE} · RISPONDI_NELLA_LINGUA",
        "Dopo la domanda, se non era nella lingua della wiki.",
        P.RISPONDI_NELLA_LINGUA, "risposta",
    ))
    if any(r.get("in_coda") for r in tutte):
        voci.append(Voce(
            "motore-coda", "La cornice delle regole in coda", MOTORE,
            f"{FILE_MOTORE} · GUARDRAIL_IN_CODA",
            "Dopo la domanda, per ultima; {regole} sono le regole «in coda».",
            P.GUARDRAIL_IN_CODA, "risposta",
        ))
    for i, regola in enumerate(regole):
        if regola.get("in_coda"):
            voci.append(Voce(
                f"guardrail-{i}", "Regola in coda", PACK, f"pack.json · guardrail.regole[{i}].regola",
                "Dopo la domanda, per ultima: la più difficile da dimenticare.",
                str(regola.get("regola", "")), "risposta", str(regola.get("nome", i)),
            ))

    # La correzione.
    voci += [
        Voce(
            "motore-rimedio", "Correggi la risposta", MOTORE, f"{FILE_MOTORE} · RIMEDIO",
            "Se la verifica scarta la prima stesura: si chiede di riscriverla.",
            P.RIMEDIO, "correzione",
        ),
        Voce(
            "ripiego", "Il ripiego", PACK, "pack.json · ripiego",
            "Se anche la correzione è scartata. Non va al modello: lo legge chi "
            "scrive. Vuoto, vale quello del motore.",
            str(raw.get("ripiego", "")), "correzione",
        ),
        Voce(
            "motore-ripiego", "Il ripiego del motore", MOTORE, f"{FILE_MOTORE} · NON_VERIFICABILE",
            "Se anche la correzione è scartata e il chatbot non ha un suo ripiego.",
            P.NON_VERIFICABILE, "correzione",
        ),
    ]
    return voci


# Il modello di partenza di un chatbot nuovo (Fase 10, gruppo 8).
MODELLO = Path(__file__).resolve().parents[3] / "packs" / "modello"


def di_partenza(id: str) -> str:
    """Il testo del modello di partenza per un prompt del pack, se ne ha uno."""
    if id == "sistema":
        file = MODELLO / "prompts" / "sistema.md"
        return file.read_text(encoding="utf-8") if file.is_file() else ""
    if id == "ripiego":
        return str(_raw(MODELLO / "pack.json").get("ripiego", ""))
    return ""


def per_passo(voci: list[Voce]) -> list[tuple[Passo, list[Voce], list[Voce]]]:
    """Ogni passo con le sue voci: quelle del motore e quelle del chatbot."""
    return [
        (
            p,
            [v for v in voci if v.passo == p.id and v.origine == MOTORE],
            [v for v in voci if v.passo == p.id and v.origine == PACK],
        )
        for p in PASSI
    ]


def composto(pack: Path) -> tuple[str, int]:
    """Il prompt di sistema come arriva al modello, e il peso in token stimati
    di cio' che entra in ogni turno (sistema + guardrail in coda)."""
    wiki = WikiConfig.load(pack / "pack.json")
    testo = P.system_message(wiki.sistema, wiki.guardrail_testo, wiki.guardrail_citazioni)["content"]
    return testo, token_del_prompt(wiki)


# ---------- il salvataggio ----------

def _scrivi(file: Path, testo: str) -> None:
    """Scrive per intero o non scrive: un file a meta' romperebbe il pack."""
    file.parent.mkdir(parents=True, exist_ok=True)
    modo = file.stat().st_mode & 0o777 if file.exists() else 0o644
    fd, provvisorio = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(testo)
        os.chmod(provvisorio, modo)
        os.replace(provvisorio, file)
    except BaseException:
        Path(provvisorio).unlink(missing_ok=True)
        raise


def _json(dati: dict[str, Any]) -> str:
    return json.dumps(dati, indent=2, ensure_ascii=False) + "\n"


def _normalizza(testo: str) -> str:
    # Un modulo HTML manda gli a capo come \r\n.
    return testo.replace("\r\n", "\n").replace("\r", "\n")


def _nuovo_contenuto(pack: Path, id: str, testo: str) -> tuple[Path, str]:
    """Il file da riscrivere e il suo contenuto nuovo."""
    testo = _normalizza(testo)
    if id == "sistema":
        return _file_sistema(pack), testo.rstrip("\n") + "\n"
    if id == "ripiego":
        file = pack / "pack.json"
        raw = _raw(file)
        raw["ripiego"] = testo.strip()
        return file, _json(raw)
    if id.startswith("guardrail-"):
        file = pack / "pack.json"
        raw = _raw(file)
        regole = (raw.get("guardrail") or {}).get("regole", [])
        try:
            regola = regole[int(id.removeprefix("guardrail-"))]
        except (ValueError, IndexError):
            raise KeyError(id) from None
        regola["regola"] = testo.strip()
        return file, _json(raw)
    tipo, _, resto = id.partition(":")
    server_nome, _, tool = resto.partition(":")
    if tipo in ("quando", "dopo") and tool:
        file = pack / "mcp_servers.json"
        raw = _raw(file)
        for server in raw.get("servers", []):
            if server.get("name") == server_nome and tool in (server.get("tools") or {}):
                scheda = server["tools"][tool]
                if tipo == "quando":
                    scheda["quando"] = [
                        v.strip() for v in testo.split(SEPARATORE_QUANDO) if v.strip()
                    ]
                else:
                    scheda["dopo_il_risultato"] = testo.strip()
                return file, _json(raw)
    raise KeyError(id)


def comune(pack: Path, nome: str, accesa: bool) -> None:
    """Accende o spegne una regola comune per il pack. Come `salva`: se il
    pack non passa piu' il controllo, il file torna com'era."""
    if nome not in R.CATALOGO:
        raise KeyError(nome)
    file = pack / "pack.json"
    vecchio = file.read_text(encoding="utf-8")
    raw = json.loads(vecchio)
    prima = set(forma(pack))
    R.imposta(raw.setdefault("guardrail", {}), nome, accesa)
    _scrivi(file, _json(raw))
    nuovi = [p for p in forma(pack) if p not in prima]
    if nuovi:
        _scrivi(file, vecchio)
        raise NonSalvato(nuovi)


def salva(pack: Path, id: str, testo: str) -> list[str]:
    """Riscrive il prompt `id` del pack. Se porta problemi nuovi al controllo
    del pack, rimette il file com'era e solleva `NonSalvato`.

    Restituisce i problemi che il pack aveva gia' prima: non bloccano, ma il
    cruscotto li mostra.
    """
    if not id or not any(v.id == id and v.modificabile for v in elenco(pack)):
        raise KeyError(id)
    prima = set(forma(pack))
    file, contenuto = _nuovo_contenuto(pack, id, testo)
    vecchio = file.read_text(encoding="utf-8") if file.exists() else None
    _scrivi(file, contenuto)
    dopo = forma(pack)
    nuovi = [p for p in dopo if p not in prima]
    if nuovi:
        if vecchio is None:
            file.unlink(missing_ok=True)
        else:
            _scrivi(file, vecchio)
        raise NonSalvato(nuovi)
    return dopo


def ricarica(stato: Any, pack: Path) -> None:
    """Il servizio usa subito i prompt nuovi, senza riavviare.

    La configurazione del pack si rilegge per intero. Delle schede degli
    strumenti cambiano solo `quando` e `dopo_il_risultato`: la connessione ai
    server e l'elenco dei loro strumenti restano quelli dell'avvio.
    """
    wiki = WikiConfig.load(pack / "pack.json")
    stato.wiki_config = wiki
    agente = getattr(stato, "agent", None)
    if agente is not None:
        agente.wiki = wiki
    # Il recupero tiene la sua configurazione (quante pagine entrano nel
    # contesto): si rifa' sullo stesso indice, senza rileggere la wiki.
    indice = getattr(stato, "indice", None)
    if indice is not None and getattr(stato, "sources", None) is not None:
        from ..agent.recupero import Recupero

        stato.recupero = Recupero(indice, wiki, stato.sources, getattr(stato, "site", ""))
        if agente is not None:
            agente.recupero = stato.recupero
    mcp = getattr(stato, "mcp", None)
    if mcp is None:
        return
    raw = _raw(mcp.percorso)
    for voce in raw.get("servers", []):
        server = mcp.servers.get(voce.get("name"))
        if server is None:
            continue
        for tool, dati in (voce.get("tools") or {}).items():
            if tool in server.schede:
                server.schede[tool] = dataclasses.replace(
                    server.schede[tool],
                    quando=tuple(dati.get("quando", ())),
                    dopo_il_risultato=str(dati.get("dopo_il_risultato", "")),
                )


__all__ = ["Voce", "Passo", "PASSI", "NonSalvato", "elenco", "per_passo", "comune", "composto", "salva", "ricarica", "TETTO_PROMPT"]
