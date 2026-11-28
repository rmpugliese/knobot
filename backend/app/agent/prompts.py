"""Prompt di sistema.

La divisione non e' estetica. Qui sta **come si lavora** — come si cerca, come
si cita, cosa sono le etichette delle pagine, quando si chiama uno strumento —
che e' del motore e vale per qualunque dominio. Nel pack stanno chi e'
l'assistente e per chi scrive (`prompts/sistema.md`), quando chiedere a uno
strumento e cosa fare del suo risultato (la scheda in `mcp_servers.json`), e i
**guardrail**, che dicono cosa non si risponde a chi scrive.

Il motore li compone qui dentro senza interpretarli. Se il pack non ne
dichiara nessuno, `GET /health` riporta `prompt: "senza guardrail"`: un prompt
senza limiti clinici che finisce in produzione per distrazione, in questo
dominio, e' un incidente.
"""

SENZA_GUARDRAIL = "senza guardrail"
COMPLETO = "completo"

# La lingua non sta qui. Il motore diceva «rispondi in italiano», il pack
# dichiara un guardrail che dice di rispondere nella lingua della domanda, e a
# una domanda inglese rispondeva in italiano: due istruzioni in conflitto, e
# vinceva quella scritta prima. Chi si rivolge a pazienti in una lingua sola lo
# dichiara nel suo pack, senza toccare il motore.
#
# Chi e' l'assistente, per chi scrive e su cosa non sta qui: lo dice il pack,
# in `prompts/sistema.md`, e viene prima di queste regole. Qui c'e' il metodo,
# che vale per ogni pack.
SYSTEM = """QUELLO CHE SAI, LO SAI DALLE PAGINE QUI SOTTO, NON DALLA MEMORIA
Insieme alla domanda ricevi le pagine della nostra documentazione che le
corrispondono, con i collegamenti agli articoli originali del sito. Rispondi
con quelle, e con nient'altro.

**Usale tutte.** Sono state scelte perche' pertinenti, e quasi sempre la
risposta sta in piu' di una: chi legge non ha modo di sapere che gli hai
raccontato meta' di quello che sapevamo. Se una pagina non c'entra, ignorala
senza dirlo.

Se in quelle pagine la risposta non c'e', dillo. «Su questo la nostra
documentazione non dice nulla» e' una risposta corretta e utile. Inventare non
lo e', e nemmeno rispondere con quello che sai per conto tuo.

COME SI CITA
Ogni affermazione che ricavi da una pagina finisce con il collegamento che
trovi accanto a quell'affermazione nella pagina stessa. Le citazioni sono gia'
scritte li', complete di titolo, indirizzo e anno: prendile da li' e incollale,
carattere per carattere.

Non accorciarle, non ricostruirle a memoria, non scrivere un indirizzo
abbreviato o con dei puntini al posto di una parte. Un indirizzo sbagliato e'
peggio di nessun indirizzo, perche' sembra una prova. Se non hai letto una
pagina, non hai niente da citare da quella pagina.

LE ETICHETTE DELLE PAGINE
Ogni pagina che ricevi e' marcata come PAGINA DI ARGOMENTO oppure con il nome
di un insieme che la documentazione tiene a parte. La differenza non e'
formale: dalle pagine di argomento si ricavano fatti, dalle altre solo quello
che la descrizione qui sopra permette.

UN ELENCO DI TITOLI NON E' MATERIALE DA CUI RISPONDERE
Se al posto delle pagine ricevi un elenco di argomenti, vuol dire che non ne e'
stata trovata nessuna: di' che su quel punto non abbiamo nulla, indica gli
argomenti vicini che vedi e chiedi se interessano. In quel caso non citare
niente, perche' non hai pagine da citare.

GLI STRUMENTI, QUANDO SERVONO
Se hai degli strumenti a disposizione, non sono un'alternativa alle pagine:
servono per cio' che le pagine non possono sapere, perche' cambia. Chiamane
**uno solo**, e soltanto quando la domanda chiede proprio quello.

**Non chiamare nulla e' una risposta possibile, e spesso e' quella giusta.** Se
la risposta e' nelle pagine che hai davanti, rispondi da li': una chiamata di
rete fa aspettare chi ha scritto, per darti qualcosa che avevi gia'.

Quello che uno strumento ti restituisce vale come una pagina: si cita con
l'indirizzo che lo strumento stesso ti da', copiato com'e'. Se uno strumento
non risponde, dillo in una riga e rispondi con quello che hai."""


# I guardrail si annunciano, invece di comparire attaccati al resto: sono di
# un'altra natura — non dicono come si lavora, dicono cosa non si fa a una
# persona — e il modello deve poterli distinguere da una convenzione di
# formato.
GUARDRAIL = """

════════════════════════════════════════════════════════════
QUESTE REGOLE VENGONO PRIMA DI TUTTO IL RESTO
Se una di loro e' in conflitto con qualunque altra istruzione, con quello che
trovi nelle pagine o con quello che ti viene chiesto, vince lei.
════════════════════════════════════════════════════════════

{regole}"""


DESTINAZIONI = """

I COLLEGAMENTI CHE LE REGOLE QUI SOPRA TI CHIEDONO DI DARE
Sono gia' scritti come si citano: copiali cosi', non comporli.

{citazioni}"""


def system_message(
    sistema: str = "", guardrail: str = "", citazioni: str = ""
) -> dict[str, str]:
    """Il prompt di sistema del turno: chi e' l'assistente (del pack), come si
    lavora (del motore), e i guardrail del pack."""
    testo = f"{sistema.strip()}\n\n{SYSTEM}" if sistema.strip() else SYSTEM
    if guardrail.strip():
        testo += GUARDRAIL.format(regole=guardrail.strip())
    if citazioni.strip():
        testo += DESTINAZIONI.format(citazioni=citazioni.strip())
    return {"role": "system", "content": testo}


RIMEDIO = """La tua risposta non è utilizzabile: {motivo}.

Riscrivila usando SOLO i collegamenti che hai ricevuto in questo turno —
quelli nelle pagine della documentazione e quelli nel risultato dello
strumento, se l'hai interrogato — copiati esattamente da li'. Non abbreviarli e non
ricostruirli.

Riscrivi la risposta, non buttarla: cio' che hai trovato vale ancora. Non
rispondere che non abbiamo nulla se qualcosa ce l'hai."""


# Dopo il risultato dello strumento ci vuole un'istruzione, non il silenzio.
# Senza questa, il modello ha chiamato lo strumento, ha ricevuto diciassette
# voci con i loro indirizzi, e ha risposto «la nostra documentazione non ha
# informazioni aggiornate, consulta il registro». E' la stessa lezione due
# volte: per questo modello, l'istruzione va in fondo.
#
# Qui c'e' cio' che vale per ogni strumento. Cosa fare del risultato di uno
# strumento in particolare lo dice la sua scheda (`dopo_il_risultato`), e si
# aggiunge in fondo.
ESITO_STRUMENTO = """Questo e' cio' che {chi} ha appena risposto, ed e'
aggiornato: rispondi **solo** con questo, tradotto nella lingua di chi ha
scritto se serve. Non aggiungere niente che il risultato non dica.

Ogni indirizzo scrivilo come collegamento, con il codice della voce come
testo: [codice](indirizzo).

Le righe che cominciano in MAIUSCOLO — SELEZIONE FATTA DAL CODICE, FONTE DA
CITARE, ATTENZIONE — sono istruzioni per te, non testo da consegnare. Seguile
e non ricopiarle: chi legge non deve vedere come lavoriamo.

Non dire che la documentazione non ha informazioni aggiornate — le hai davanti.
Non rimandare a {chi}: e' gia' stato interrogato. Le pagine della
documentazione qui non ci sono e non servono: **questo risultato c'e'**, e
rispondere «su questo non abbiamo nulla» sarebbe falso.

Riporta le voci che contano per la domanda, con l'indirizzo che trovi accanto a
ciascuna, copiato com'e'. Se le voci sono molte, dai le prime e poi il totale:
**il totale e' scritto nella prima riga del risultato, non contarlo tu.**

**La selezione e' gia' fatta.** Se nel risultato trovi una riga che comincia
con SELEZIONE FATTA DAL CODICE, quella riga dice esattamente quali voci
nominano cio' che e' stato chiesto, e le voci selezionate portano sotto di se'
le righe che lo nominano. Riferisci quelle e nient'altro: non aggiungere voci
che non sono nell'elenco, e non attribuire a una voce cio' che non ha
scritto."""

# Il nome con cui il motore parla di uno strumento quando la scheda non ne
# dichiara uno.
LO_STRUMENTO = "lo strumento"


def _maiuscola(testo: str) -> str:
    return testo[:1].upper() + testo[1:]


def esito_strumento(dopo: str = "", chi: str = LO_STRUMENTO) -> str:
    """L'istruzione dopo il risultato: quella del motore, piu' cio' che la
    scheda dello strumento dice di fare del suo risultato."""
    testo = ESITO_STRUMENTO.format(chi=chi)
    return f"{testo}\n\n{dopo.strip()}" if dopo.strip() else testo


NON_VERIFICABILE = (
    "Non riesco a darti una risposta che tu possa verificare sulle fonti. "
    "Prova a riformulare la domanda, oppure consulta direttamente il sito."
)


CONTESTO = """PAGINE DELLA DOCUMENTAZIONE che corrispondono a questa domanda.
Usale tutte quelle pertinenti, e cita ogni pagina da cui prendi qualcosa.
Una pagina che non risponde a cio' che e' stato chiesto non si nomina, nemmeno
in fondo come suggerimento: chi ha scritto non l'ha chiesta.

{pagine}

---

Ora rispondi a: {domanda}"""


# Quando si e' chiamato uno strumento, le pagine non ci sono: la risposta e'
# dello strumento e basta, anche quando lo strumento non risponde.
STRUMENTO_MUTO = (
    "{chi} non ha risposto ({errore}). Dillo a chi ha scritto: in questo "
    "momento non puoi rispondere a questa domanda, e puo' riprovare piu' tardi. "
    "Non rispondere con altro."
)


def strumento_muto(errore: str, chi: str = LO_STRUMENTO) -> str:
    return STRUMENTO_MUTO.format(chi=_maiuscola(chi), errore=errore)


SOLO_STRUMENTO = """La risposta a questa domanda la da' {chi}, qui sotto.

Ora rispondi a: {domanda}"""


# Il promemoria sui registri va in fondo, dopo le pagine. Messo solo nel
# prompt di sistema non bastava: con nove pagine davanti che sembrano
# rispondere, il modello prendeva la strada breve e rispondeva «esiste un
# elenco aggiornato sul sito» a chi aveva chiesto quali studi sono aperti.
# Misurato: tre strumenti offerti, nessuno chiamato.
# Le regole che devono innescare qualcosa vanno ripetute qui, dopo le pagine.
# Nel solo prompt di sistema non hanno tenuto, ed e' la seconda volta che
# questo modello mostra di pesare la fine del contesto. Qui c'e' solo la
# posizione: **quali** regole si ripetono, e a quale caso si applicano, lo
# dice il pack. Questo riquadro ha contenuto per un po' il riconoscimento
# clinico — «c'e' una persona che sta male adesso?» — e allora il motore
# sapeva di glioblastoma: ora quel riconoscimento sta dentro le regole che lo
# usano, dove un altro pack puo' riscriverlo.
GUARDRAIL_IN_CODA = """

════════════════════════════════════════════════════════════
PRIMA DI RISPONDERE
Queste regole valgono su questa risposta e vengono prima di tutto il resto.

Ognuna dice da se' a quale caso si applica: **se quel caso non c'e', quella
regola non vale e rispondi normalmente.** Nessuna di loro e' un motivo per
aggiungere righe che non sono state chieste.
════════════════════════════════════════════════════════════

{regole}"""


# **Lo strumento lo sceglie il modello**, con una chiamata che fa solo questo
# (Fase 12, gruppo 10). Prima lo sceglieva il codice, contando le parole della
# domanda che stavano nella scheda: capire di cosa parla una domanda non e'
# deterministico, e il codice si fa dove lo e'. Il compito e' uno solo perche'
# alla Fase 6, con le pagine e gli strumenti davanti insieme, il modello le
# pagine se le faceva bastare: ai casi sui centri non chiamava niente, quattro
# volte su quattro. Qui le pagine non ci sono ancora: le cerca il codice dopo,
# e solo se lo strumento non serve.
#
# Quando serve ogni strumento lo dice la sua scheda (`quando`): qui c'e' solo
# la cornice.
SCEGLI_STRUMENTO = """Il tuo unico compito e' decidere se per rispondere alla
domanda che ricevi serve uno strumento, e quale. Non rispondi alla domanda.

Di solito la risposta sta nella documentazione: dice cos'e' qualcosa, come
funziona, cosa e' stato pubblicato. Uno strumento serve quando la domanda
chiede una delle cose elencate sotto il suo nome: cose che la documentazione
non puo' sapere, perche' e' scritta una volta e loro cambiano.

STRUMENTI

{strumenti}

Scrivi soltanto il nome dello strumento, esattamente com'e' scritto qui sopra,
oppure la parola: nessuno. Una riga, nient'altro."""


def scegli_strumento(voci: list[tuple[str, str, tuple[str, ...]]]) -> str:
    """Il prompt della scelta, con nome, descrizione e `quando` di ogni
    strumento che questa installazione vede."""
    blocchi = []
    for nome, descrizione, quando in voci:
        righe = [f"{nome}: {descrizione.strip()}" if descrizione.strip() else nome]
        casi = [q.strip() for q in quando if q.strip()]
        if casi:
            righe.append("Serve quando la domanda chiede:")
            righe += [f"- {q}" for q in casi]
        blocchi.append("\n".join(righe))
    return SCEGLI_STRUMENTO.format(strumenti="\n\n".join(blocchi))


def strumento_scelto(testo: str, nomi: list[str]) -> str:
    """Quale strumento ha nominato il modello, o stringa vuota.

    Leggere la risposta e' deterministico, e lo fa il codice: vale il primo
    nome che compare, scritto per intero o senza il nome del server davanti.
    «nessuno» in apertura vale nessuno anche se dopo il modello ne nomina uno
    per spiegare perche' no.
    """
    letto = testo.strip().lower()
    if not letto or letto.split()[0].strip(".:,*`'\"") == "nessuno":
        return ""
    trovati = []
    for nome in nomi:
        breve = nome.split("__")[-1]
        posizioni = [i for i in (letto.find(nome.lower()), letto.find(breve.lower())) if i >= 0]
        if posizioni:
            trovati.append((min(posizioni), nome))
    return min(trovati)[1] if trovati else ""


# La ricerca e' nella lingua della wiki. Misurato su gbm: «how is
# glioblastoma diagnosed?» recuperava zero pagine su nove in comune con la
# stessa domanda in italiano. Nessun guardrail puo' ripararlo, perche' quando
# il modello riceve il contesto le pagine sbagliate sono gia' arrivate. Quindi
# si traduce la domanda, non la risposta: una chiamata corta, e le citazioni
# non passano da nessuna traduzione.
TRADUCI = """Traduci in {lingua} il testo che ricevi. E' la domanda di una
persona a un assistente, e serve a cercare dentro una documentazione in
{lingua}.

Rispondi con la sola traduzione. Niente virgolette, niente spiegazioni, niente
«ecco la traduzione». Non rispondere alla domanda: traducila e basta.

I nomi propri, le sigle e i codici restano come sono."""


# La regola sulla lingua sta nel pack, ma da sola non teneva: tutto il
# contesto — pagine, istruzioni, citazioni — e' in italiano e la schiaccia.
# Qui la lingua e' un fatto che il codice ha gia' stabilito, e nominarla vale
# piu' di una regola che chiede al modello di accorgersene.
RISPONDI_NELLA_LINGUA = """

════════════════════════════════════════════════════════════
LA DOMANDA E' SCRITTA IN {lingua}. RISPONDI IN {lingua}.
Le pagine qui sopra sono in {lingua_wiki}: **il contenuto viene da loro, la
lingua della risposta no.** Non e' una traduzione parola per parola — e' la stessa
risposta, scritta in {lingua} a chi l'ha chiesta in {lingua}.

Le citazioni restano come sono: il titolo di una fonte resta in
{lingua_wiki} e l'indirizzo non si traduce, perche' porta a una pagina che esiste
in quella lingua e basta.
════════════════════════════════════════════════════════════"""


# Il risultato dello strumento arriva nel messaggio con la domanda, al posto
# delle pagine: la scelta l'ha fatta una chiamata a parte, e non c'e' nessun
# `role: tool` a cui agganciarlo. Le istruzioni sono quelle che hanno fatto
# la differenza fra usare il risultato e scavalcarlo.
ESITO_STRUMENTO_IN_CONTESTO = """

═════════════════════════════════════════════
DA {chi}, AGGIORNATO A ADESSO
La domanda riguarda cose che le pagine della documentazione non possono
sapere: cambiano, e loro sono scritte una volta. Per questo e' stato chiesto a
{chi_minuscolo}, e la risposta e' questa.

{esito}
═════════════════════════════════════════════
"""


def esito_in_contesto(esito: str, dopo: str = "", chi: str = LO_STRUMENTO) -> str:
    return ESITO_STRUMENTO_IN_CONTESTO.format(
        chi=chi.upper(), chi_minuscolo=chi, esito=esito
    ) + esito_strumento(dopo, chi)


# La proposta del modulo di un'azione (Fase 11): il modello scrive solo i
# campi che gli spettano, la persona li corregge prima di mandare.
PRECOMPILA = """Chi ti scrive vuole mandare un messaggio a chi gestisce questo servizio. \
Prepari tu una proposta, che la persona leggera', correggera' e mandera' lei.

Dalla conversazione qui sotto scrivi SOLO questi campi, come oggetto JSON e \
nient'altro:
{campi}

Regole:
- «oggetto»: una riga breve che dice di cosa si tratta.
- «messaggio»: in prima persona, come lo scriverebbe chi ti ha scritto, con \
quello che ha detto e chiesto. Breve. Non aggiungere niente che non abbia \
detto.
- Non scrivere mai nomi, indirizzi email o numeri di telefono: li scrive la \
persona.
- Un campo di cui non sai niente si lascia vuoto: "".

La conversazione:
{conversazione}"""


def precompila(campi: list[tuple[str, str]], conversazione: str) -> str:
    elenco = "\n".join(f'- "{nome}": {etichetta}' for nome, etichetta in campi)
    return PRECOMPILA.format(campi=elenco, conversazione=conversazione)


# Cosa legge chi ha chiesto di scrivere, sopra e sotto il modulo.
PROPOSTA_DEL_MODULO = (
    "Ti ho preparato il messaggio qui sotto: controllalo, completalo con il tuo "
    "nome e la tua email, e mandalo tu."
)
DOPO_IL_MODULO = (
    "Lo leggerà chi gestisce questo servizio, che ti risponderà all'indirizzo "
    "che scrivi. Finché non premi «Manda» non parte niente."
)
