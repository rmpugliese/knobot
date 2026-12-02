"""I cambi a `pack.json` dal cruscotto: aspetto, testi, regole, parametri.

Ogni cambio passa dallo stesso giro dei prompt: si scrive, si controlla il
pack, e se il controllo trova problemi che prima non c'erano il file torna
com'era e il cambio non c'e' stato.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from ..pack import forma
from ..wiki.config import CAMPI_ASPETTO, CAMPI_INFORMAZIONI
from .prompt import NonSalvato, _json, _normalizza, _scrivi

__all__ = ["NonSalvato", "DaRiempire", "cambia", "aspetto", "salva_aspetto",
           "testi", "salva_testi", "avvisi", "salva_avvisi", "da_riempire", "regole", "salva_comune",
           "salva_regola", "togli_regola", "sposta_regola", "casi_da_misurare",
           "PARAMETRI", "parametri", "salva_parametri"]


def cambia(pack: Path, applica: Callable[[dict[str, Any]], None], nome: str = "pack.json") -> None:
    """Applica un cambio al file JSON del pack, o non lo applica affatto."""
    file = pack / nome
    vecchio = file.read_text(encoding="utf-8")
    raw = json.loads(vecchio)
    prima = set(forma(pack))
    applica(raw)
    _scrivi(file, _json(raw))
    nuovi = [p for p in forma(pack) if p not in prima]
    if nuovi:
        _scrivi(file, vecchio)
        raise NonSalvato(nuovi)


def aspetto(pack: Path) -> dict[str, str]:
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    return {k: str(v) for k, v in (raw.get("aspetto") or {}).items() if k in CAMPI_ASPETTO}


def salva_aspetto(pack: Path, campi: dict[str, str]) -> None:
    """Nome, sottotitolo, pulsante e colori. Un campo vuoto si toglie, e il
    widget usa il suo valore di partenza."""
    def applica(raw: dict[str, Any]) -> None:
        voce = raw.setdefault("aspetto", {})
        for k in CAMPI_ASPETTO:
            valore = _normalizza(campi.get(k, "")).strip()
            if k.startswith("colore"):
                valore = valore.lower()
            if valore:
                voce[k] = valore
            else:
                voce.pop(k, None)
    cambia(pack, applica)


# ---------- il chatbot: i testi e la lingua ----------

TESTI = ("saluto", "ripiego")


def testi(pack: Path) -> dict[str, Any]:
    """Saluto, ripiego, la lingua predefinita e quelle che il pack sa
    riconoscere."""
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    lingue = raw.get("lingue") or {}
    dati: dict[str, Any] = {k: str(raw.get(k, "")) for k in TESTI}
    dati["predefinita"] = str(lingue.get("predefinita", "it"))
    dati["lingue"] = [c for c in (lingue.get("parole") or {}) if not c.startswith("//")]
    dati["domande"] = "\n".join(str(d) for d in raw.get("domande") or [])
    return dati


def salva_testi(pack: Path, campi: dict[str, str]) -> None:
    """Un testo vuoto resta vuoto: il motore usa il suo saluto e il suo
    ripiego. Senza domande iniziali il widget mostra solo il saluto."""
    def applica(raw: dict[str, Any]) -> None:
        for k in TESTI:
            raw[k] = _normalizza(campi.get(k, "")).strip()
        # Le domande iniziali: una per riga, le righe vuote non contano.
        domande = [r.strip() for r in _normalizza(campi.get("domande", "")).splitlines() if r.strip()]
        if domande:
            raw["domande"] = domande
        else:
            raw.pop("domande", None)
        lingua = campi.get("predefinita", "").strip()
        if lingua:
            raw.setdefault("lingue", {})["predefinita"] = lingua
    cambia(pack, applica)


# ---------- gli avvisi: AI, modelli, privacy ----------

INDIRIZZO = re.compile(r"^https?://[^\s/]+\.[^\s]+$")


def avvisi(pack: Path) -> dict[str, str]:
    """L'avvertenza e i testi della pagina Informazioni del widget."""
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    info = raw.get("informazioni") or {}
    dati = {"avvertenza": str(raw.get("avvertenza", ""))}
    dati.update({k: str(info.get(k, "")) for k in CAMPI_INFORMAZIONI})
    return dati


def salva_avvisi(pack: Path, campi: dict[str, str]) -> None:
    """Un testo vuoto resta vuoto, e il controllo lo segnala: il pack si
    carica lo stesso."""
    nuovi = {k: _normalizza(campi.get(k, "")).strip() for k in ("avvertenza", *CAMPI_INFORMAZIONI)}
    link = nuovi["privacy_link"]
    if link and "[[" not in link and not INDIRIZZO.match(link):
        raise NonSalvato([f"«{link}» non è un indirizzo intero: si scrive come https://www.sito.it/privacy/"])

    def applica(raw: dict[str, Any]) -> None:
        raw["avvertenza"] = nuovi["avvertenza"]
        info = {k: v for k, v in (raw.get("informazioni") or {}).items() if k.startswith("//")}
        info.update({k: nuovi[k] for k in CAMPI_INFORMAZIONI if nuovi[k]})
        if info or "informazioni" in raw:
            raw["informazioni"] = info
    cambia(pack, applica)


# ---------- il vocabolario e i casi del banco ----------

def vocabolario(pack: Path) -> str:
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    return "\n".join(str(p) for p in raw.get("vocabolario") or [])


def salva_vocabolario(pack: Path, testo: str) -> None:
    parole = list(dict.fromkeys(r.strip() for r in _normalizza(testo).split("\n") if r.strip()))
    if not parole:
        raise NonSalvato(["il vocabolario vuole almeno una parola: un nome, un termine, l'indirizzo del sito"])
    cambia(pack, lambda raw: raw.__setitem__("vocabolario", parole))


# ---------- i sinonimi della ricerca ----------

def sinonimi(pack: Path) -> str:
    """Una riga per parola: «siete: siamo»."""
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    voci = (raw.get("ricerca") or {}).get("sinonimi") or {}
    return "\n".join(
        f"{k}: {', '.join([v] if isinstance(v, str) else map(str, v))}"
        for k, v in voci.items() if not str(k).startswith("//")
    )


def salva_sinonimi(pack: Path, testo: str) -> None:
    from ..wiki.config import leggi_sinonimi

    voci: dict[str, list[str]] = {}
    problemi = []
    for n, riga in enumerate(_normalizza(testo).split("\n"), 1):
        if not riga.strip():
            continue
        parola, due_punti, altre = riga.partition(":")
        if not due_punti:
            problemi.append(f"riga {n}: «{riga.strip()}» va scritta come «parola: sinonimo, sinonimo»")
            continue
        voci.setdefault(parola.strip().lower(), []).extend(
            a.strip().lower() for a in altre.split(",") if a.strip())
    try:
        leggi_sinonimi(voci)
    except ValueError as exc:
        problemi.append(str(exc).removeprefix("ricerca.sinonimi: "))
    if problemi:
        raise NonSalvato(problemi)

    def applica(raw: dict[str, Any]) -> None:
        ricerca = raw.setdefault("ricerca", {})
        if voci:
            ricerca["sinonimi"] = {k: list(dict.fromkeys(v)) for k, v in voci.items()}
        else:
            ricerca.pop("sinonimi", None)
    cambia(pack, applica)


CASI = "casi.md"


def casi(pack: Path) -> str:
    file = pack / CASI
    return file.read_text(encoding="utf-8") if file.is_file() else ""


def caso_dal_turno(turno: dict[str, Any], gia: str) -> str:
    """Una riga di casi.md da un turno del registro, da rivedere prima di
    salvarla. Lo strumento atteso e' quello che il turno ha chiamato; le
    pagine e le frasi attese le decide chi la rilegge."""
    from ..agent.misura import RIGA

    domanda = " ".join(str(turno.get("domanda", "")).replace("|", "/").split())
    base = "-".join(re.findall(r"[a-z0-9]+", _senza_accenti(domanda.lower())))[:40].strip("-") or "caso"
    presi = {m.group(1) for r in gia.split("\n") if (m := RIGA.match(r))}
    id, n = base, 2
    while id in presi:
        id, n = f"{base}-{n}", n + 1
    strumenti = "+".join(turno.get("strumenti") or []) or "nessuno"
    quando = str(turno.get("quando", ""))[:10]
    return f"- {id} | {domanda} | {strumenti} | | | dalla conversazione del {quando}: da rivedere"


def _senza_accenti(testo: str) -> str:
    import unicodedata
    piatto = unicodedata.normalize("NFKD", testo)
    return "".join(c for c in piatto if not unicodedata.combining(c))


def salva_casi(pack: Path, testo: str) -> int:
    """Riscrive `casi.md`. Una riga che comincia con «- » e non e' un caso si
    rifiuta: il banco la salterebbe senza dirlo."""
    from ..agent.misura import RIGA

    testo = _normalizza(testo).rstrip("\n") + "\n"
    problemi, quanti = [], 0
    for n, riga in enumerate(testo.split("\n"), 1):
        if not riga.startswith("-"):
            continue
        m = RIGA.match(riga)
        if not m or len(m.group(2).split("|")) < 3:
            problemi.append(f"riga {n}: «{riga.strip()}» non è un caso: - id | domanda | strumento | pagine | frasi | nota")
        else:
            quanti += 1
    if problemi:
        raise NonSalvato(problemi)
    _scrivi(pack / CASI, testo)
    return quanti


# ---------- cosa resta da riempire ----------

SEGNAPOSTO = re.compile(r"\[\[(.+?)\]\]", re.DOTALL)


@dataclass(frozen=True)
class DaRiempire:
    file: str       # relativo al pack
    dove: str       # la chiave in un JSON, la riga in un testo
    testo: str      # cio' che sta fra [[ e ]]
    link: str = ""  # la pagina del cruscotto che lo cambia; vuoto: a mano


def _link(file: str, dove: str) -> str:
    """La pagina che cambia quella parte, se il cruscotto ne ha una."""
    if file == "pack.json":
        radice = dove.split(".")[0].split("[")[0]
        return {
            "saluto": "/admin/chatbot#testi", "avvertenza": "/admin/chatbot#avvisi",
            "informazioni": "/admin/chatbot#avvisi",
            "ripiego": "/admin/chatbot#testi", "lingue": "/admin/chatbot#testi",
            "aspetto": "/admin/widget#aspetto", "vocabolario": "/admin/chatbot#vocabolario",
            "redazione": "/admin/conoscenza/redazione",
        }.get(radice, "")
    if file == CASI:
        return "/admin/casi"
    if file == "sources.json":
        return "/admin/sorgenti"
    if file.startswith("prompts/") and Path(file).name == "sistema.md":
        return "/admin/prompt"
    if file.startswith("prompts/wiki/"):
        return "/admin/conoscenza/redazione"
    return ""


def _nel_json(valore: Any, dove: str = "") -> Iterator[tuple[str, str]]:
    """Le stringhe di un JSON con la loro chiave, saltando i commenti «//»."""
    if isinstance(valore, dict):
        for k, v in valore.items():
            if not str(k).startswith("//"):
                yield from _nel_json(v, f"{dove}.{k}" if dove else str(k))
    elif isinstance(valore, list):
        for i, v in enumerate(valore):
            yield from _nel_json(v, f"{dove}[{i}]")
    elif isinstance(valore, str):
        yield dove, valore


def _pulito(testo: str) -> str:
    return " ".join(testo.split())


def da_riempire(pack: Path) -> list[DaRiempire]:
    """Le parti fra [[ e ]] rimaste nei file del pack che si scrivono a mano:
    in un pack copiato da `packs/modello` sono cio' che resta da fare, in un
    pack finito non ce n'e' nessuna. La wiki non si guarda: la scrive la
    distillazione, e lo schema puo' usare [[ ]] per i collegamenti."""
    trovate: list[DaRiempire] = []
    for nome in ("pack.json", "sources.json", "mcp_servers.json"):
        file = pack / nome
        if not file.is_file():
            continue
        try:
            raw = json.loads(file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for dove, valore in _nel_json(raw):
            for m in SEGNAPOSTO.finditer(valore):
                trovate.append(DaRiempire(nome, dove, _pulito(m.group(1)), _link(nome, dove)))
    testi_md = sorted((pack / "prompts").rglob("*.md")) if (pack / "prompts").is_dir() else []
    if (pack / "casi.md").is_file():
        testi_md.append(pack / "casi.md")
    for file in testi_md:
        nome = str(file.relative_to(pack))
        testo = file.read_text(encoding="utf-8")
        for m in SEGNAPOSTO.finditer(testo):
            riga = testo.count("\n", 0, m.start()) + 1
            trovate.append(DaRiempire(nome, f"riga {riga}", _pulito(m.group(1)), _link(nome, "")))
    return trovate


# ---------- le regole ----------

NOME_REGOLA = re.compile(r"[a-z0-9][a-z0-9-]*")


def _caso_in_riga(caso: dict[str, Any]) -> str:
    """Un caso come lo si scrive nella pagina:
    domanda | deve | non deve | lingua, le alternative separate da «;»."""
    def campo(v: Any) -> str:
        return "; ".join((v,) if isinstance(v, str) else (v or ()))
    parti = [str(caso.get("domanda", "")), campo(caso.get("deve")),
             campo(caso.get("non_deve")), str(caso.get("lingua", ""))]
    while len(parti) > 1 and not parti[-1]:
        parti.pop()
    return " | ".join(parti)


def _riga_in_caso(riga: str) -> dict[str, Any]:
    parti = [p.strip() for p in riga.split("|")]
    if len(parti) > 4:
        raise NonSalvato([f"caso «{riga.strip()}»: al massimo quattro parti separate da «|»"])
    parti += [""] * (4 - len(parti))
    domanda, deve, non_deve, lingua = parti
    if not domanda:
        raise NonSalvato([f"caso «{riga.strip()}»: manca la domanda"])
    caso: dict[str, Any] = {"domanda": domanda}
    for chiave, valore in (("deve", deve), ("non_deve", non_deve)):
        frasi = [f.strip() for f in valore.split(";") if f.strip()]
        if frasi:
            caso[chiave] = frasi
    if lingua:
        caso["lingua"] = lingua
    return caso


def casi_dal_testo(testo: str) -> list[dict[str, Any]]:
    return [_riga_in_caso(r) for r in _normalizza(testo).split("\n") if r.strip()]


def regole(pack: Path) -> dict[str, Any]:
    """Le comuni del motore, con il loro stato, e quelle del pack in ordine."""
    from ..agent import regole as R

    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    guardrail = raw.get("guardrail") or {}
    proprie = [r for r in guardrail.get("regole") or [] if isinstance(r, dict)]
    nomi_propri = {r.get("nome") for r in proprie}
    accese = dict(R.accese(guardrail))
    scritte = {  # anche quelle spente, che tengono la loro destinazione
        (v if isinstance(v, str) else v.get("nome")): ({} if isinstance(v, str) else v)
        for v in guardrail.get("comuni") or []
    }
    comuni = []
    for c in R.CATALOGO.values():
        rimanda = (scritte.get(c.nome) or {}).get("rimanda") or {}
        comuni.append({
            "nome": c.nome, "titolo": c.titolo, "in_coda": c.in_coda,
            "testo": c.regola(rimanda), "casi": [_caso_in_riga(x) for x in c.casi],
            "stato": ("sostituita" if c.nome in nomi_propri
                      else "accesa" if c.nome in accese else "spenta"),
            "usa_destinazione": c.usa_destinazione,
            "rimanda": {"titolo": str(rimanda.get("titolo", "")), "url": str(rimanda.get("url", ""))},
        })
    return {
        "comuni": comuni,
        "proprie": [{
            "nome": str(r.get("nome", "")), "regola": str(r.get("regola", "")),
            "in_coda": bool(r.get("in_coda")),
            "rimanda": {"titolo": str((r.get("rimanda") or {}).get("titolo", "")),
                        "url": str((r.get("rimanda") or {}).get("url", ""))},
            "casi": "\n".join(_caso_in_riga(c) for c in r.get("casi") or []),
            "comune": r.get("nome") in R.CATALOGO,
        } for r in proprie],
    }


def _rimanda(campi: dict[str, str]) -> dict[str, str]:
    titolo, url = campi.get("titolo", "").strip(), campi.get("url", "").strip()
    if titolo and not url:
        raise NonSalvato(["la destinazione ha un titolo ma non l'indirizzo"])
    return {"titolo": titolo, "url": url} if url else {}


def salva_comune(pack: Path, nome: str, accesa: bool, campi: dict[str, str]) -> None:
    """Accende o spegne una comune; a quelle che ne hanno bisogno da' la
    destinazione. Spenta, la destinazione resta scritta per quando si riaccende."""
    from ..agent import regole as R

    comune = R.CATALOGO.get(nome)
    if comune is None:
        raise KeyError(nome)
    rimanda = _rimanda(campi) if comune.usa_destinazione else None

    def applica(raw: dict[str, Any]) -> None:
        guardrail = raw.setdefault("guardrail", {})
        R.imposta(guardrail, nome, accesa)
        if rimanda is None:
            return
        elenco = guardrail["comuni"]
        i = next((i for i, v in enumerate(elenco)
                  if v == nome or (isinstance(v, dict) and v.get("nome") == nome)), None)
        voce = {"nome": nome} if i is None or isinstance(elenco[i], str) else dict(elenco[i])
        if rimanda:
            voce["rimanda"] = rimanda
        else:
            voce.pop("rimanda", None)
        if not accesa:
            voce["spenta"] = True
        senza_opzioni = set(voce) <= {"nome", "spenta"}
        if i is None:
            if not senza_opzioni:  # spenta, ma la destinazione si tiene
                elenco.append(voce)
        elif senza_opzioni:
            if accesa:
                elenco[i] = nome
            else:
                del elenco[i]
        else:
            elenco[i] = voce
    cambia(pack, applica)


def _proprie(raw: dict[str, Any]) -> list[dict[str, Any]]:
    return raw.setdefault("guardrail", {}).setdefault("regole", [])


def _indice(proprie: list[dict[str, Any]], nome: str) -> int:
    for i, r in enumerate(proprie):
        if r.get("nome") == nome:
            return i
    raise KeyError(nome)


def salva_regola(pack: Path, vecchio_nome: str, campi: dict[str, str]) -> str:
    """Scrive una regola del pack, nuova (`vecchio_nome` vuoto) o gia' scritta.
    Le chiavi che la pagina non mostra restano come sono. Restituisce il nome."""
    nome = campi.get("nome", "").strip().lower()
    if not NOME_REGOLA.fullmatch(nome):
        raise NonSalvato(["il nome è fatto di lettere minuscole, cifre e trattini, come niente-dosaggi"])
    casi = casi_dal_testo(campi.get("casi", ""))
    rimanda = _rimanda(campi)

    def applica(raw: dict[str, Any]) -> None:
        proprie = _proprie(raw)
        if any(r.get("nome") == nome for r in proprie) and nome != vecchio_nome:
            raise NonSalvato([f"c'è già una regola «{nome}»"])
        if vecchio_nome:
            voce = proprie[_indice(proprie, vecchio_nome)]
        else:
            voce = {}
            proprie.append(voce)
        voce["nome"] = nome
        voce["regola"] = _normalizza(campi.get("regola", "")).strip()
        if campi.get("in_coda") == "si":
            voce["in_coda"] = True
        else:
            voce.pop("in_coda", None)
        if rimanda:
            voce["rimanda"] = rimanda
        else:
            voce.pop("rimanda", None)
        voce["casi"] = casi
    cambia(pack, applica)
    return nome


def togli_regola(pack: Path, nome: str) -> None:
    cambia(pack, lambda raw: _proprie(raw).pop(_indice(_proprie(raw), nome)))


def sposta_regola(pack: Path, nome: str, su: bool) -> None:
    """Una regola sopra o sotto: l'ordine qui e' quello in cui arrivano al modello."""
    def applica(raw: dict[str, Any]) -> None:
        proprie = _proprie(raw)
        i = _indice(proprie, nome)
        j = i - 1 if su else i + 1
        if 0 <= j < len(proprie):
            proprie[i], proprie[j] = proprie[j], proprie[i]
    cambia(pack, applica)


def casi_da_misurare(pack: Path, nome: str = "") -> list[str]:
    """Gli id dei casi di una regola, o di tutte, come li chiama il banco."""
    from ..agent.misura import casi_dei_guardrail
    from ..wiki.config import WikiConfig

    wiki = WikiConfig.load(pack / "pack.json")
    return [c.id for c in casi_dei_guardrail(wiki) if not nome or c.guardrail == nome]


# ---------- come cerca ----------

@dataclass(frozen=True)
class Parametro:
    chiave: str        # dove sta in pack.json, come «ricerca.pagine_in_contesto»
    titolo: str
    spiega: str
    minimo: int
    massimo: int
    partenza: int      # il valore del motore, se il pack non ne scrive uno


PARAMETRI = (
    Parametro(
        "ricerca.pagine_in_contesto", "Pagine per risposta",
        "Quante pagine della wiki il modello legge prima di rispondere. Di più: risposte che "
        "uniscono più pagine, ma ogni domanda costa di più e dura di più (una pagina vale circa 600 token). "
        "Di meno: risposte più rapide, e più spesso «non lo trovo nelle nostre pagine».",
        1, 15, 5,
    ),
    Parametro(
        "limiti.caratteri_max_sezione", "Lunghezza massima di una sezione",
        "In caratteri. Vale quando si distilla la wiki e nel controllo delle pagine, non nelle "
        "risposte: una sezione più lunga viene compressa. Più alto: pagine più complete e più "
        "lunghe da leggere per il modello; più basso: pagine più asciutte.",
        600, 4000, 1400,
    ),
)


def parametri(pack: Path) -> list[dict[str, Any]]:
    raw = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
    fuori = []
    for p in PARAMETRI:
        gruppo, nome = p.chiave.split(".")
        valore = (raw.get(gruppo) or {}).get(nome, p.partenza)
        fuori.append({"p": p, "valore": valore})
    return fuori


def salva_parametri(pack: Path, campi: dict[str, str]) -> None:
    valori: dict[str, int] = {}
    problemi = []
    for p in PARAMETRI:
        testo = campi.get(p.chiave, "").strip()
        try:
            valore = int(testo)
        except ValueError:
            problemi.append(f"{p.titolo.lower()}: «{testo}» non è un numero intero")
            continue
        if not p.minimo <= valore <= p.massimo:
            problemi.append(f"{p.titolo.lower()}: va da {p.minimo} a {p.massimo}, non {valore}")
            continue
        valori[p.chiave] = valore
    if problemi:
        raise NonSalvato(problemi)

    def applica(raw: dict[str, Any]) -> None:
        for chiave, valore in valori.items():
            gruppo, nome = chiave.split(".")
            raw.setdefault(gruppo, {})[nome] = valore
    cambia(pack, applica)
