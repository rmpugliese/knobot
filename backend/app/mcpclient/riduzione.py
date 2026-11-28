"""La riduzione di un risultato, dichiarata e non decisa.

Un'interrogazione sugli studi in reclutamento in Italia restituisce 156.779
caratteri — circa quarantamila token, contro i 32.768 caricati nel modello — e
dentro ci sono tutte le sedi di ogni studio, Phoenix e Los Angeles comprese,
per una domanda sull'Italia. Passarlo per intero non e' possibile, e farlo
riassumere a un modello sarebbe una seconda occasione di inventare: il taglio
e' meccanico, e ogni strumento dichiara il suo nella propria scheda.

Si riduce **appiattendo**, non tagliando: dei 44.638 caratteri dei trattamenti
il 73% e' struttura JSON, e le 354 voci stanno in 13.461 caratteri una per
riga. Quando anche cosi' non basta si tronca per voci intere, e si dice quante
su quante: una lista tagliata in mezzo a una voce e' un dato falso.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

CAMPO = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass
class Ridotto:
    testo: str
    # Gli indirizzi tenuti: diventano citabili per questo turno, e nient'altro.
    indirizzi: set[str] = field(default_factory=set)
    voci: int = 0
    omesse: int = 0
    grezzo: int = 0


def _valore(dato: Any) -> str:
    if dato is None:
        return ""
    if isinstance(dato, bool):
        return "sì" if dato else "no"
    if isinstance(dato, (int, float)):
        return str(dato)
    if isinstance(dato, list):
        return ", ".join(_valore(v) for v in dato if v not in (None, ""))
    if isinstance(dato, dict):
        return ", ".join(f"{k}: {_valore(v)}" for k, v in dato.items())
    return str(dato).strip()


def _testo_dentro(voce: dict[str, Any], campo: str, chiave: str) -> str:
    dentro = voce.get(campo) or {}
    if isinstance(dentro, dict):
        return str(dentro.get(chiave, "") or "")
    return str(dentro or "")


def _riempi(modello: str, voce: dict[str, Any]) -> str:
    """`str.format` alzerebbe un'eccezione su un campo assente.

    Un registro che smette di mandare un campo non deve far fallire un turno:
    la riga esce senza quel pezzo, e si vede.
    """
    return CAMPO.sub(lambda m: _valore(voce.get(m.group(1))), modello)


def _unisci_per_caso(voci: list[dict[str, Any]], campo: str) -> list[dict[str, Any]]:
    """«Temozolomide» 369 e «TEMOZOLOMIDE» 12 sono lo stesso farmaco.

    La deduplica del server non normalizza il caso, e un conteggio spezzato in
    due e' un numero sbagliato in entrambe le righe. Si sommano i numeri e si
    tiene la grafia della voce piu' numerosa, che e' quella canonica.
    """
    gruppi: dict[str, list[dict[str, Any]]] = {}
    for voce in voci:
        chiave = str(voce.get(campo, "")).strip().lower()
        gruppi.setdefault(chiave, []).append(voce)

    fuori: list[dict[str, Any]] = []
    for insieme in gruppi.values():
        if len(insieme) == 1:
            fuori.append(insieme[0])
            continue
        numerici = {
            k for v in insieme for k, x in v.items() if isinstance(x, (int, float))
        }
        principale = max(
            insieme,
            key=lambda v: max(
                (x for x in v.values() if isinstance(x, (int, float))), default=0
            ),
        )
        unito = dict(principale)
        for k in numerici:
            unito[k] = sum(v.get(k, 0) or 0 for v in insieme)
        fuori.append(unito)
    return fuori


PAROLA = re.compile(r"[a-z0-9]{3,}")


def _termini_utili(
    domanda: str,
    testi: list[str],
    parole_vuote: frozenset[str] = frozenset(),
    tieni_assenti: bool = False,
) -> list[str]:
    """Le parole della domanda che distinguono alcune voci dalle altre.

    Niente elenchi di sinonimi e niente parole del dominio nel codice: una
    parola e' utile se compare in qualche voce e non in quasi tutte, e lo dice
    il conteggio. «Glioblastoma» sta nei criteri di quasi ogni studio e non ne
    indica nessuno; «MGMT» in tre su diciassette, e indica quelli.

    Il limite e' dichiarato: la domanda e' in italiano e i criteri in inglese,
    quindi passano i termini che le due lingue condividono — i marcatori
    (MGMT, IDH, EGFR), i farmaci, i codici. «Non metilato» non aggancia
    «unmethylated», ed e' giusto che non lo faccia inventando.

    Le parole di servizio arrivano dal pack, che ne tiene gia' un elenco per la
    ricerca: e' lo stesso concetto, parole che non dicono di cosa parla la
    domanda. Servono perche' alcune sono parole inglesi vere — «per» sta in
    *per protocol*, «non» in *non-measurable* — e il conteggio da solo non le
    toglie.
    """
    if not testi:
        return []
    bassi = [t.lower() for t in testi]
    fuori = []
    for parola in dict.fromkeys(PAROLA.findall(domanda.lower())):
        if parola in parole_vuote or not any(c.isalpha() for c in parola):
            continue
        quante = sum(1 for t in bassi if _nomina(t, parola))
        if 0 < quante <= len(bassi) / 2:
            fuori.append(parola)
        elif quante == 0 and tieni_assenti:
            # Un nome che non c'e' e' un'informazione, dove le voci sono nomi:
            # «curcumina non compare» si puo' dire, e va detto per quello che
            # significa. Lasciandolo cadere, il codice taceva e il modello
            # deduceva: «non ci sono studi sulla curcumina», che e' falso —
            # l'elenco tiene solo gli interventi con almeno due studi.
            fuori.append(parola)
    return fuori


VOCALI = "aeio"


def _forme(parola: str) -> list[str]:
    """La parola e la sua radice, quando la radice serve.

    In italiano il nome di un farmaco e' quello inglese con una vocale in
    fondo: lomustina/lomustine, metformina/metformin, curcumina/curcumin. Senza
    questa regola «lomustina» non aggancia «Lomustine», e il numero che sta
    scritto nel risultato tocca leggerlo al modello — che alla prova ha
    risposto 47 dove c'era 84.

    Vale da otto lettere in su, cioe' con una radice di almeno sette. Con la
    soglia a sei, «clinici» diventava «clinic» e agganciava *clinical* in sei
    studi su diciassette: una radice corta non e' un nome, e' una parola
    qualunque che due lingue si somigliano.
    """
    if len(parola) >= 8 and parola[-1] in VOCALI:
        return [parola, parola[:-1]]
    return [parola]


def _nomina(testo: str, parola: str) -> bool:
    """Confine di parola all'inizio, non sottostringa.

    Cercando dentro le parole, «studi» agganciava *studies* e «non» agganciava
    *none*: bastava a far risultare utile mezza domanda italiana dentro criteri
    scritti in inglese. Col confine, le parole di servizio non agganciano piu'
    niente e spariscono da sole, senza un elenco da mantenere.
    """
    for forma in _forme(parola):
        coda = r"\w*" if forma != parola else r"\b"
        if re.search(rf"\b{re.escape(forma)}{coda}", testo, re.IGNORECASE):
            return True
    return False


def _righe_che_nominano(testo: str, termini: list[str]) -> list[str]:
    righe = []
    for riga in testo.splitlines():
        pulita = riga.strip(" \t*-")
        if pulita and any(_nomina(riga, t) for t in termini):
            righe.append(pulita)
    return righe


def _sottovoci(voce: dict[str, Any], scheda: dict[str, Any], argomenti: dict[str, Any]) -> str:
    """Un elenco dentro la voce, ridotto a una riga: le sedi di uno studio.

    `solo_se` lega un campo della sottovoce a un argomento della chiamata:
    {"country": "country"} tiene le sedi del paese chiesto. Le altre
    riguardano posti dove nessuno che scrive al bot andra'.
    """
    campo = scheda.get("campo", "")
    tieni = scheda.get("tieni") or []
    dentro = voce.get(campo) or [] if campo else []
    if not isinstance(dentro, list) or not tieni:
        return ""
    filtri = {
        chiave: argomenti[argomento]
        for chiave, argomento in (scheda.get("solo_se") or {}).items()
        if argomenti.get(argomento)
    }
    dentro = [
        s for s in dentro
        if isinstance(s, dict) and all(s.get(k) == v for k, v in filtri.items())
    ]
    if not dentro:
        return ""
    pezzi = []
    for s in dentro:
        parti = [_valore(s.get(k)) for k in tieni]
        parti = [p for p in parti if p]
        if not parti:
            continue
        pezzi.append(f"{parti[0]}" + (f" ({', '.join(parti[1:])})" if parti[1:] else ""))
    if not pezzi:
        return ""
    etichetta = scheda.get("etichetta") or campo
    dove = f" in {', '.join(str(v) for v in filtri.values())}" if filtri else ""
    return f"  {etichetta}{dove}: " + "; ".join(pezzi)


def riduci(
    grezzo: str,
    scheda: dict[str, Any],
    argomenti: dict[str, Any] | None = None,
    domanda: str = "",
    parole_vuote: frozenset[str] = frozenset(),
) -> Ridotto:
    """Applica la scheda al risultato. Senza scheda, il risultato passa intero.

    `domanda` serve al filtro: quali voci nominano cio' che e' stato chiesto e'
    una ricerca su testo, non un giudizio, e il codice la fa senza sbagliare.
    Delegata, ha prodotto una tabella di cinque studi con un criterio di
    inclusione che non hanno.
    """
    argomenti = argomenti or {}
    if not scheda:
        return Ridotto(testo=grezzo, grezzo=len(grezzo))

    try:
        dati = json.loads(grezzo)
    except json.JSONDecodeError:
        # Non tutti i risultati sono JSON, e un testo non si riduce a schede.
        return Ridotto(testo=grezzo, grezzo=len(grezzo))

    radice = scheda.get("radice")
    voci = dati.get(radice) if isinstance(dati, dict) and radice else dati
    if not isinstance(voci, list):
        return Ridotto(testo=grezzo, grezzo=len(grezzo))

    if scheda.get("unisci_ignorando_il_caso"):
        voci = _unisci_per_caso(voci, scheda["unisci_ignorando_il_caso"])

    totale = len(voci)
    tetto_voci = int(scheda.get("voci_massime", 0)) or totale
    tenute = voci[:tetto_voci]

    dettaglio = scheda.get("dettaglio") or {}
    # Un campo lungo che serve solo quando la voce e' una. Per gbm i criteri di
    # eleggibilita': il 34% del payload, che in un elenco di diciassette studi
    # non serve a nessuno e per un solo studio costa mille token.
    con_dettaglio = bool(dettaglio) and (
        len(tenute) == 1 or not dettaglio.get("solo_se_unica", True)
    )

    # Il filtro: la selezione la fa il codice e la scrive in chiaro, poi il
    # modello la riferisce. Prima passava l'elenco intero e la selezione la
    # doveva fare lui: ha attribuito a cinque studi su diciassette un criterio
    # che nessuno dei cinque nomina.
    modelli_filtro = scheda.get("righe") or []
    filtro = scheda.get("filtra_per_domanda") or {}
    termini: list[str] = []
    nominano: dict[int, list[str]] = {}
    if filtro and domanda:
        campo = filtro.get("campo", "")
        if campo == "*":
            # Il bersaglio e' la riga come la vedra' il modello: per i
            # trattamenti il nome e il conteggio stanno li', e citare la riga
            # intera significa consegnare la risposta gia' fatta.
            dentro = [
                "\n".join(r for r in (_riempi(m, voce) for m in modelli_filtro) if r.strip())
                for voce in tenute
            ]
        else:
            dentro = [
                _testo_dentro(voce, campo, filtro.get("chiave", ""))
                for voce in tenute
            ]
        # Un termine che il pack ha gia' fissato come argomento non puo'
        # distinguere niente: il risultato e' gia' tutto filtrato per quello.
        # «Italia» agganciava *Italy* nei criteri di studi che sono in Italia
        # per definizione.
        fissi = [str(v) for v in argomenti.values() if isinstance(v, str)]
        # L'assenza si dichiara solo dove le voci sono nomi. Nei criteri, che
        # sono prosa inglese, «recidiva» non comparirebbe mai e dirlo sarebbe
        # fuorviante: il concetto c'e', in un'altra lingua.
        termini = [
            termine
            for termine in _termini_utili(
                domanda,
                dentro,
                # Le parole che nominano il registro stesso non selezionano
                # niente dentro al registro, e le dichiara la scheda: sono
                # sue, non del pack, perche' cambiano da un registro
                # all'altro. Finche' la domanda era italiana e i dati inglesi
                # non si notavano; con la domanda in inglese, «clinical» ha
                # selezionato sei studi su diciassette.
                parole_vuote | frozenset(filtro.get("parole_di_servizio") or ()),
                bool(filtro.get("assenza_informativa")),
            )
            if not any(_nomina(valore, termine) for valore in fissi)
        ]
        if termini:
            for i, testo_voce in enumerate(dentro):
                righe = _righe_che_nominano(testo_voce, termini)
                if righe:
                    nominano[i] = righe
            if nominano:
                # Se qualcosa aggancia, i termini assenti non aggiungono nulla
                # e confonderebbero la frase.
                termini = [
                    x for x in termini
                    if any(_nomina(testo_voce, x) for testo_voce in dentro)
                ]
            # Trovato cio' che la domanda chiedeva, i criteri interi non
            # servono piu': bastano le righe che lo nominano, e il risultato
            # passa da 59.010 caratteri a poche migliaia.
            con_dettaglio = False

    modelli = scheda.get("righe") or []
    indirizzi: set[str] = set()
    blocchi: list[str] = []

    # Selezionare e poi consegnare comunque tutto non e' selezionare. Col
    # risultato intero sotto, il modello e' andato a pescare in trecento
    # cinquanta righe e ha appaiato il numero di una voce al nome di un'altra
    # — «Fluzoparib with Temozolomide: 323 studi», che non esiste. Le voci che
    # non nominano cio' che e' stato chiesto restano contate nella frase, e
    # basta.
    # Quante ne aveva tolte il tetto, prima che la selezione ne togliesse
    # altre: sono due cose diverse e vanno dette in modo diverso. Una voce non
    # selezionata non e' «omessa», e' una voce che non nomina cio' che e' stato
    # chiesto — e la frase della selezione lo dice gia'.
    troncate = totale - len(tenute)
    escluse = 0
    if nominano:
        escluse = len(tenute) - len(nominano)
        tenute = [voce for i, voce in enumerate(tenute) if i in nominano]
        nominano = {i: nominano[vecchio] for i, vecchio in enumerate(sorted(nominano))}

    for indice, voce in enumerate(tenute):
        righe = [_riempi(m, voce) for m in modelli]
        righe = [r for r in righe if r.strip()]
        if scheda.get("sottovoci"):
            riga = _sottovoci(voce, scheda["sottovoci"], argomenti)
            if riga:
                righe.append(riga)
        if con_dettaglio:
            testo = _testo_dentro(voce, dettaglio.get("campo", ""), dettaglio.get("chiave", ""))
            if testo:
                etichetta = dettaglio.get("etichetta") or dettaglio.get("chiave") or dettaglio.get("campo")
                righe.append(f"  {etichetta}:\n" + testo.strip())
        # Il blocco serve quando cio' che nomina il termine sta in un campo che
        # la riga non mostra — i criteri di eleggibilita'. Se il bersaglio e'
        # la riga stessa, ripeterla la duplica: il modello ha appaiato il
        # numero di una voce al nome di un'altra.
        if indice in nominano and filtro.get("campo") != "*":
            etichetta = filtro.get("etichetta", "nel testo")
            righe.append(
                f"  NOMINA «{'», «'.join(termini)}» {etichetta}:\n    "
                + "\n    ".join(nominano[indice])
            )
        for campo in scheda.get("indirizzi", []):
            url = _valore(voce.get(campo))
            if url.startswith("http"):
                indirizzi.add(url)
        if righe:
            blocchi.append("\n".join(righe))

    omesse = troncate
    coda: list[str] = []
    if scheda.get("nota"):
        coda.append(scheda["nota"])

    # La selezione, scritta per esteso. E' la risposta alla domanda, e la sa
    # il codice: al modello resta di riferirla, non di ricavarla.
    if termini:
        parole = "«" + "», «".join(termini) + "»"
        quanti = len(nominano)
        if quanti:
            # Le voci qui sopra sono gia' tutte e sole quelle selezionate:
            # rielencarle le duplicherebbe, ed e' duplicando che il modello ha
            # appaiato il numero di una voce al nome di un'altra.
            selezione = (
                f"SELEZIONE FATTA DAL CODICE: delle {totale} voci, "
                + (f"le {quanti} qui sopra sono tutte e sole quelle che nominano "
                   if quanti > 1
                   else "quella qui sopra e' l'unica che nomina ")
                + parole
                + (f". Le altre {escluse} NON lo nominano" if escluse != 1
                   else ". L'altra NON lo nomina")
                + ": non significa che siano escluse, significa che su quel "
                "punto non dicono nulla. Rispondi con queste, non contare tu, "
                "e non attribuire a nessuna voce cio' che non c'e' scritto "
                "accanto al suo nome."
            )
        else:
            selezione = (
                f"SELEZIONE FATTA DAL CODICE: nessuna delle {totale} voci "
                f"nomina {parole}. Riferisci questo — che in questo elenco non "
                "compare — e **non dire che non esiste, ne' che non se ne sa "
                "nulla**: non e' quello che significa, e la riga qui sotto "
                "spiega perche'. Se le pagine "
                "della documentazione ne parlano, la risposta e' li': dalle, "
                "con le loro citazioni."
            )
        coda.insert(0, selezione)

    tetto = int(scheda.get("caratteri_massimi", 0))
    if tetto:
        # Si tronca per voci intere: mezza voce e' un dato falso.
        while blocchi and len("\n".join(blocchi)) > tetto:
            blocchi.pop()
            omesse += 1

    if omesse:
        coda.append(f"(mostrate {len(blocchi)} voci su {totale}; {omesse} omesse)")

    testo = "\n".join(blocchi)

    # Il totale lo sa il codice: chiederlo al modello significa chiedergli di
    # contare, e alla prima prova ha elencato dieci studi su diciassette
    # scrivendo «totale: 10». Qualunque dato che il codice ha non si delega.
    intestazione = scheda.get("intestazione")
    if intestazione and not nominano:
        # Con una selezione in corso l'intestazione direbbe «352 trattamenti,
        # elencati qui sotto: 2», che si legge come un troncamento. Lo dice
        # gia' la frase della selezione, e meglio.
        testa = (
            str(intestazione)
            .replace("{voci}", str(totale))
            .replace("{mostrate}", str(len(blocchi)))
        )
        testo = f"{testa}\n\n{testo}" if testo else testa

    # La fonte dello strumento, pronta da copiare. Serve ai risultati che non
    # hanno un indirizzo per voce: i centri specializzati non ne hanno uno, e
    # senza questa riga una risposta corretta sui centri non poteva citare
    # niente — la verifica la bocciava e il rimedio la faceva collassare in
    # «su questo non abbiamo nulla».
    fonte = scheda.get("fonte") or {}
    if fonte.get("url"):
        indirizzi.add(fonte["url"])
        coda.insert(
            0,
            f"FONTE DA CITARE per queste informazioni, copiala cosi': "
            f"([{fonte.get('titolo', 'fonte')}]({fonte['url']}))",
        )

    if coda:
        testo = testo + "\n\n" + "\n".join(coda) if testo else "\n".join(coda)

    return Ridotto(
        testo=testo or "(nessun risultato)",
        indirizzi=indirizzi,
        voci=len(blocchi),
        omesse=omesse,
        grezzo=len(grezzo),
    )
