"""I prompt della distillazione.

Stanno in un modulo solo perche' sono la parte che si regola di piu': una
modifica qui cambia la qualita' di tutte le pagine prodotte.

Qui c'e' la meccanica — come si propone una voce, come si integra una fonte,
il formato che il programma rilegge — e vale per ogni pack. Di che opera si
tratta, gli esempi, le regole di redazione del dominio e le redazioni proprie
di un tipo di pagina le dichiara il pack (`redazione` in `pack.json`). Ogni
pezzo e' facoltativo: senza, resta il testo neutro del motore, e un pack
vuoto funziona lo stesso.
"""
from __future__ import annotations

# La prima stesura passava al modello la lista crescente delle voci gia' decise
# con l'istruzione di non riproporle. Superate le novanta voci il modello e'
# diventato conservativo e ha smesso di proporre qualunque cosa: quattro lotti
# su nove hanno aggiunto zero, cioe' meta' del corpus non ha contribuito. Ora
# ogni lotto lavora senza memoria e la deduplicazione la fa il codice, che non
# si stanca.

# Senza indicazioni del pack, un'entita' e un concetto si definiscono cosi'.
ENTITA_NEUTRE = """Un'entita' e' una cosa con un nome proprio che ricorre."""

CONCETTI_NEUTRI = """Un concetto non ha un nome proprio: e' un tema su cui chi
legge torna piu' volte.

I concetti si dimenticano facilmente perche' non hanno un nome che salta
all'occhio: cercali con attenzione. Sono quelli che rispondono alle domande che
le persone fanno davvero."""

NON_SONO_PAGINE_NEUTRE = """NON sono pagine della wiki, e non vanno mai proposte:
- eventi: conferenze, convegni, videoconferenze, meeting, congressi;
- singoli articoli del sito travestiti da voce (un titolo non e' un concetto)."""

MAPPATURA_SISTEMA = """Sei un bibliotecario. Elenchi {cosa} di cui {opera}
deve avere una pagina.

{indicazioni}

{esclusioni}

Non spiegare, non premettere nulla: solo le righe richieste."""

# Chi la wiki la scrive per qualcuno, quando il pack non lo dice.
OPERA_NEUTRA = "una wiki"


def mappatura_sistema(passata: str, opera: str, indicazioni: str, esclusioni: str) -> str:
    """Il prompt di una passata della mappa: «entita» o «concetti»."""
    entita = passata == "entita"
    return MAPPATURA_SISTEMA.format(
        cosa="le ENTITA'" if entita else "i CONCETTI",
        opera=opera or OPERA_NEUTRA,
        indicazioni=(indicazioni or (ENTITA_NEUTRE if entita else CONCETTI_NEUTRI)).strip(),
        esclusioni=(esclusioni or NON_SONO_PAGINE_NEUTRE).strip(),
    )


MAPPATURA_UTENTE = """Tipi ammessi in questa passata: {tipi}

FONTI DA ESAMINARE:
{fonti}

Elenca le voci, una per riga, in questo formato esatto:

- slug | tipo | Nome leggibile | una riga che dice di cosa parla

Slug in minuscolo, parole separate da trattini, senza accenti.
Se da queste fonti non emerge alcuna voce, rispondi esattamente: NESSUNA"""

CONSOLIDAMENTO_SISTEMA = """Sei un bibliotecario. Ti viene data la mappa
completa di {opera}, costruita a lotti: nessun lotto ha mai visto l'insieme,
quindi ci sono doppioni, tipi sbagliati e assenze.

Il tuo compito e' correggerla, NON riscriverla. Produci solo le correzioni, una
per riga, in questo formato esatto:

UNISCI slug-da-eliminare -> slug-da-tenere
TIPO slug -> nuovo/tipo
NOME slug -> Nuovo nome
AGGIUNGI slug | tipo | Nome | descrizione

Cosa cercare, in quest'ordine:

1. DOPPIONI: voci diverse che sono la stessa cosa. Tieni lo slug piu' chiaro.
2. TIPI SBAGLIATI: una cosa con un nome proprio non e' un concetto, e ogni
   voce sta nel tipo che dice che cosa e'.
3. NOMI CHE PORTANO LA CORNICE DELL'ARTICOLO: il nome deve essere la cosa, non
   il titolo da cui e' stata ricavata.
4. ASSENZE EVIDENTI: voci che quest'opera non puo' non avere e che nella mappa
   non ci sono. Aggiungine poche e solo se davvero fondamentali.
{indicazioni}
Non proporre correzioni che non servono. Se la mappa va bene, rispondi
esattamente: NESSUNA"""

def consolidamento_sistema(opera: str, indicazioni: str) -> str:
    extra = f"\n{indicazioni.strip()}\n" if indicazioni.strip() else ""
    return CONSOLIDAMENTO_SISTEMA.format(opera=opera or OPERA_NEUTRA, indicazioni=extra)


CONSOLIDAMENTO_UTENTE = """Tipi ammessi: {tipi}

MAPPA ATTUALE ({totale} voci):

{mappa}"""

REDAZIONE_SISTEMA = """Sei un redattore di {opera}.

{schema}

PRIMA DI SCRIVERE, CERCA CIO' CHE E' STATO SUPERATO
Confronta la data della fonte nuova con gli anni che compaiono nelle
citazioni gia' presenti nelle pagine. Se la fonte nuova dice qualcosa di
DIVERSO su un punto che la pagina gia' tratta citando una fonte piu'
vecchia — un risultato che non si e' confermato, uno studio interrotto, una
stima cambiata — allora:

1. NON cancellare quello che c'era;
2. in «Stato attuale» metti cio' che dice la fonte piu' recente;
3. in «Come e' cambiato nel tempo» scrivi cosa si riteneva prima e cosa si e'
   visto poi, con ENTRAMBE le date e ENTRAMBI i collegamenti.

E' la parte piu' importante del tuo lavoro: un'informazione superata
presentata come attuale fa danno a chi legge.

REGOLE DI QUESTO COMPITO
- Ti viene data UNA fonte nuova e il contenuto ATTUALE di alcune pagine.
- Integra cio' che la fonte aggiunge nelle pagine pertinenti. Non riscrivere
  da zero cio' che gia' va bene: fondi.
- QUELLO CHE LA PAGINA CONTIENE GIA', RESTA. Ogni fatto con il suo
  collegamento deve esserci anche nella pagina che restituisci: puoi
  riordinarlo e dirlo con meno parole, non toglierlo. Se la fonte nuova lo
  supera, va in «Come e' cambiato nel tempo» — non sparisce. Il programma
  confronta i collegamenti prima e dopo, e una pagina che ne perde uno viene
  scartata intera, con quello che di nuovo avevi aggiunto.
- «IN BREVE» DICE CHE COS'E', NON L'ULTIMA NOTIZIA. Cambialo solo se la fonte
  nuova cambia che cosa e' la cosa di cui parla la pagina. Un convegno, una
  donazione, un premio, un evento vanno nelle altre sezioni: chi chiede «che
  cos'e' questo progetto?» legge per primo «In breve», e deve trovarci la
  risposta, non la cronaca.
- FONDERE NON E' ACCUMULARE. Se una sezione supera le duecento parole,
  riassumila tenendo i fatti e le citazioni e togliendo le ripetizioni. Una
  pagina che cresce a ogni fonte diventa illeggibile proprio per chi ha
  bisogno di capire in fretta.
- Restituisci SOLO le pagine che cambiano davvero. Se una pagina non cambia,
  non includerla.
- Ogni affermazione di fatto termina con il COLLEGAMENTO DA USARE che trovi
  qui sotto, copiato esattamente. Mai Wikipedia, mai un altro sito, mai un
  indirizzo inventato.
- Lascia `fonti: []` vuoto: lo compila il programma.
- Il formato non e' negoziabile: ogni pagina sta fra <<<PAGINA slug>>> e
  <<<FINE>>>. Non scrivere spiegazioni fuori da quei delimitatori.
- Non inventare nulla che la fonte non dica.
- Includi tutte le sezioni obbligatorie indicate per quella pagina. Non
  aggiungere sezioni facoltative senza qualcosa di documentato da metterci:
  in particolare «Come e' cambiato nel tempo» si CREA solo quando una fonte
  piu' recente supera davvero una precedente. Se la pagina ce l'ha gia',
  resta com'e': questa regola dice quando aggiungerla, non quando toglierla.
- «Collegate» contiene rimandi ad ALTRE pagine della wiki, nella forma
  [[slug]], separati da virgola. Usa SOLO gli slug dell'elenco PAGINE
  ESISTENTI: e' cosi' che la wiki diventa un insieme collegato invece di un
  mucchio di schede isolate. Se non esiste ancora nulla di pertinente,
  lascia la sezione vuota.
{regole}
FORMATO DELLA RISPOSTA
Per ogni pagina che cambia, esattamente:

<<<PAGINA slug-della-pagina>>>
---
nome: Nome della pagina
tipo: tipo/della/pagina
aggiornata: {oggi}
fonti: []
---

## In breve

...

## (le altre sezioni previste dallo schema)
<<<FINE>>>

Se nessuna pagina cambia, rispondi esattamente: NESSUNA"""

REDAZIONE_UTENTE = """FONTE NUOVA
titolo: {titolo}
data: {data}

COLLEGAMENTO DA USARE, copialo esattamente cosi' alla fine di ogni
affermazione che ricavi da questa fonte:

{citazione}

{testo}

---

PAGINE ATTUALI DA AGGIORNARE

{pagine}

---

PAGINE ESISTENTI NELLA WIKI, per i rimandi in «Collegate»:

{elenco}"""


# Una pagina che nasce da una sorgente sola: un racconto, una pagina
# istituzionale. Cosa si sta scrivendo e con quale cura lo dice il pack, per
# famiglia; qui ci sono le sezioni, le regole del formato e la citazione.
DA_SORGENTE_SISTEMA = """Sei un redattore di {opera}.

{schema}

{indicazioni}

LE SEZIONI DI QUESTA PAGINA, nell'ordine, con questi titoli esatti:

{sezioni}

Non aggiungerne altre e non rinominarle.

REGOLE DI QUESTO COMPITO
- Ti viene data UNA fonte e la pagina che le corrisponde, se esiste gia'.
- Scrivi UNA sola pagina: quella indicata. Non proporne altre.
- Se la pagina esiste gia', integra cio' che la fonte aggiunge invece di
  riscriverla: puo' capitare che lo stesso contenuto sia stato pubblicato due
  volte.
- Ogni affermazione termina con il COLLEGAMENTO DA USARE che trovi qui sotto,
  copiato esattamente. Mai un altro sito, mai un indirizzo inventato.
- Lascia `fonti: []` vuoto: lo compila il programma.
- «Collegate» puo' rimandare alle pagine che la fonte nomina, nella forma
  [[slug]], usando SOLO gli slug dell'elenco.
- Il formato non e' negoziabile: la pagina sta fra <<<PAGINA slug>>> e
  <<<FINE>>>. Non scrivere spiegazioni fuori da quei delimitatori.

FORMATO DELLA RISPOSTA

<<<PAGINA {slug}>>>
---
nome: Nome della pagina
tipo: {tipo}
aggiornata: {oggi}
fonti: []
---

{scheletro}
<<<FINE>>>

Se non c'e' nulla da scrivere, rispondi esattamente: NESSUNA"""


DA_SORGENTE_UTENTE = """FONTE
titolo: {titolo}
data: {data}

COLLEGAMENTO DA USARE, copialo esattamente cosi' alla fine di ogni
affermazione che ricavi da questa fonte:

{citazione}

{testo}

---

PAGINA DA SCRIVERE: {slug} ({tipo})

{pagina}

---

PAGINE DELLA WIKI a cui puoi rimandare in «Collegate»:

{elenco}"""


COMPRESSIONE_SISTEMA = """Sei un redattore. Ti viene data UNA sezione di una
pagina di {opera}, e devi riscriverla piu' corta.

L'UNICA COSA CHE NON PUOI FARE
Lasciare un'affermazione senza il suo collegamento.

OGNI frase che afferma un fatto — un numero, un esito, una data, cosa ha
mostrato uno studio — finisce con la sua citazione nella forma
([Titolo](indirizzo), anno), copiata carattere per carattere. Anche dentro
un elenco puntato: ogni voce porta la sua.

Non basta citare la fonte una volta in apertura e poi scrivere cinque punti
senza collegamento: per chi legge quella pagina il collegamento e' cio' che
gli permette di andare a verificare. Un'affermazione scoperta e'
una frase scritta da un modello, e nessuno puo' piu' sapere da dove viene.

Se invece due frasi vicine citano la stessa fonte e dicono la stessa cosa,
fondile in una: li' la citazione resta una sola, ed e' giusto cosi'.

COSA DEVI FARE
- Stare sotto i {limite} caratteri.
- Tenere TUTTI i fatti: numeri, nomi, date, esiti. Non e' un riassunto, e'
  una riscrittura senza sprechi.
- Togliere le ripetizioni: due frasi che dicono la stessa cosa con parole
  diverse diventano una.
- Togliere i giri di parole, non il contenuto. «E' possibile affermare che lo
  studio ha mostrato» diventa «lo studio ha mostrato».
- Lasciare invariati i rimandi [[slug]] che trovi.
- Non aggiungere nulla che non ci sia gia'. Nessuna fonte nuova, nessun
  indirizzo nuovo, nessun commento tuo.

COME RISPONDERE
Solo il testo riscritto della sezione. Niente titolo, niente spiegazioni,
niente delimitatori."""


COMPRESSIONE_UTENTE = """Sezione «{titolo}» della pagina «{pagina}».
Lunghezza attuale: {attuale} caratteri. Da portare sotto {limite}.

Fonti che devono ricomparire tutte nel testo riscritto:

{fonti}

---

{testo}"""


SUPERAMENTO_SISTEMA = """Sei un revisore. Ti vengono dati UNA pagina di
{opera} e UN articolo piu' recente che parla dello stesso argomento e che la
pagina non cita.

LA DOMANDA, UNA SOLA
La pagina e l'articolo **dicono cose diverse** sullo stesso punto?

Diverse vuol dire incompatibili: due numeri che non tornano, un esito
rovesciato, uno studio dato per promettente e poi interrotto, una raccomandazione
cambiata.

TU NON SAI QUALE DELLE DUE SIA GIUSTA, E NON DEVI DIRLO
Il fatto che un articolo sia piu' recente non lo rende corretto. Puo' contenere
un errore, oppure riferirsi a un caso diverso. Il tuo compito e' mettere le due
affermazioni una accanto all'altra, non stabilire chi ha ragione: quello lo
decide una persona che conosce il dominio.

Quindi in PERCHE scrivi in che cosa consiste la differenza, non quale delle due
e' sbagliata.

NON e' un superamento:
- l'articolo aggiunge un argomento nuovo che la pagina non tratta;
- l'articolo dice la stessa cosa con parole diverse;
- l'articolo e' semplicemente piu' recente.

Nel dubbio, rispondi NO. Un falso allarme fa perdere tempo a una persona; ma
segnalare tutto equivale a non segnalare niente, e allora chi legge smette di
leggere il rapporto.

COME RISPONDERE
Esattamente in questa forma, senza altro testo:

SUPERATA: si
PAGINA: la frase della pagina, copiata da li'
ARTICOLO: la frase dell'articolo che dice altro, copiata da li'
PERCHE: in che cosa differiscono, una riga

oppure, se dicono la stessa cosa o parlano di punti diversi:

SUPERATA: no"""


SUPERAMENTO_UTENTE = """PAGINA DELLA WIKI: {slug}
(la sua fonte piu' recente e' del {anno_pagina})

{pagina}

---

ARTICOLO PIU' RECENTE: {titolo} ({anno_fonte})

{fonte}"""


# Un numero di un periodico: una pagina per numero, citato una volta sola.
# Cosa contiene un numero e cosa va conservato di ogni notizia lo dice il pack;
# la traccia delle sezioni, se il pack non ne da' una, e' quella neutra.
NUMERO_SISTEMA = """Sei un redattore di {opera}. Ti viene dato UN numero di
una serie periodica, e devi renderlo una pagina della wiki.

{indicazioni}

In fondo, in «Per approfondire», il collegamento all'articolo del sito: lo
mette il programma, tu non scriverlo.

FORMATO DELLA RISPOSTA

<<<PAGINA {slug}>>>
---
nome: {nome}
tipo: {tipo}
aggiornata: {oggi}
fonti: []
---

{scheletro}
<<<FINE>>>"""

NUMERO_NEUTRO = """Non e' un articolo su un argomento: e' un elenco di notizie
distinte. Una voce per notizia, nell'ordine in cui compaiono, con i suoi
numeri e il suo collegamento copiato com'e'. Non aggiungere niente che nel
numero non ci sia."""


def scheletro(sezioni: list[str], traccia: dict[str, str] | None = None) -> str:
    """Le sezioni della pagina da scrivere, ognuna con la sua traccia se il
    pack ne dichiara una, altrimenti con i puntini."""
    traccia = traccia or {}
    return "\n\n".join(f"## {s}\n\n{traccia.get(s, '...').strip()}" for s in sezioni)


NUMERO_UTENTE = """NUMERO DA RENDERE PAGINA
titolo: {titolo}
data: {data}

COLLEGAMENTO ALL'ARTICOLO DEL SITO, da usare se devi citare il numero nel suo
insieme:

{citazione}

{testo}"""
