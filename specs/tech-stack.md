# Tech Stack

Ogni voce è una decisione presa, non una preferenza. Cambiarla richiede una
revisione esplicita, non un commit.

## Backend

| Scelta | Versione | Perché |
|---|---|---|
| Python | 3.11+ | È la lingua del resto dell'ecosistema (`clinicaltrials`, `gbmllm`): un solo linguaggio da mantenere. |
| FastAPI | ≥0.115 | Async nativo, necessario per lo streaming SSE e per parlare con più server MCP in parallelo. |
| uv | ≥0.9 | Gestione dipendenze e venv riproducibili. |
| httpx | ≥0.27 | Un solo client HTTP async per LLM, WordPress e diagnostica. |
| pydantic-settings | ≥2.5 | Configurazione 12-factor: tutto da env, niente costanti nel codice. |
| mcp (SDK ufficiale) | ≥1.2 | Client MCP per stdio, SSE e streamable HTTP. |
| pypdf | ≥5.0 | I documenti PDF come sorgenti (Fase 11b): testo per pagina e indice del documento. BSD, solo Python, nulla da compilare; scelta di Roberto il 26 novembre 2026 al posto di PyMuPDF (AGPL). Solo nell'importatore. |

## Modello linguistico

**Il backend non conosce nessun fornitore.** Parla esclusivamente l'interfaccia
OpenAI-compatible `/v1/chat/completions`, quindi Ollama, LM Studio, vLLM e i
provider cloud sono intercambiabili cambiando `LLM_BASE_URL`.

### Un modello solo, finché regge

**Il default è un modello unico** che fa sia l'orchestrazione sia i contenuti.
Un solo servizio da tenere acceso, una sola configurazione, meno memoria, meno
latenza — e soprattutto nessun passaggio di consegne fra due modelli, che è la
parte che nessuno specifica mai bene e che poi si rompe in produzione.

La divisione in **orchestratore** (che sceglie gli strumenti) e **advisor**
(che scrive i contenuti di merito) resta un piano di riserva, non un piano. Si
adotta solo se una misura dice che serve.

**Cosa sappiamo oggi, per davvero.** In Fase 1 `medgemma-4b-it-gbm-qlora`,
servito da LM Studio, ha chiamato correttamente uno strumento con un innesco
ovvio. È incoraggiante e non è una prova: la selezione degli strumenti si
degrada con il loro numero e con l'ambiguità della richiesta.

**Quando si divide.** Due punti di misura già nella roadmap:

- **Fase 4** — tre strumenti della wiki, da concatenare (`wiki_search` poi
  `wiki_read`). Serve una catena a due passaggi, non una chiamata secca;
- **Fase 6** — otto strumenti, fra wiki e sperimentazioni cliniche, con
  sovrapposizioni semantiche vere (cercare *nella wiki* contro cercare *fra gli
  studi*).

Se in quei punti la scelta degli strumenti sbaglia in modo misurabile, si
separa l'orchestrazione. Non prima, e non per timore.

### Cosa ha detto la Fase 4 (16 settembre 2026)

La Fase 4 doveva essere il primo punto di misura dell'ipotesi del modello
unico, con tre strumenti da concatenare. La misura c'è stata, e ha risposto a
una domanda diversa da quella che le avevamo posto.

**Dodici casi, due modelli locali, cinque esecuzioni.** Il banco è
`python -m app.agent misura`, e i casi stanno nel `casi.md` di ogni pack. Ciò che si è ripetuto in ogni esecuzione:

- il modello leggeva **una pagina sola** dove cinque erano pertinenti;
- sceglieva l'insieme sbagliato — su «chi è Roberto Pugliese» andava fra i
  racconti invece che fra le pagine di argomento, tutte le volte;
- rispondeva da un elenco di titoli senza aprirne nessuno.

Tutti i difetti stavano **nelle decisioni**, nessuno nella scrittura. Tolte le
decisioni — le pagine pertinenti le recupera il codice — le pagine attese sono
finite nel contesto 12 volte su 12, e il tempo mediano è passato da 41 a 21
secondi.

**Quindi il verdetto sul modello unico non è ancora stato dato**, e si sposta
alla Fase 6: qui non ci sono più strumenti da scegliere, e misurare la scelta
di strumenti che non esistono non dice nulla. Quello che sappiamo oggi è più
stretto e più utile: *un modello locale da venti miliardi di parametri
risponde bene quando non deve decidere nulla.*

**Il criterio che ne esce, e che vale oltre questa fase.** Si dà uno strumento
a un modello solo dove **non chiamarlo è una risposta possibile**. Interrogare
il registro delle sperimentazioni cliniche lo è: costa una chiamata di rete e
dipende da cosa il paziente ha scritto. Recuperare le pagine pertinenti della
wiki non lo è: vanno recuperate sempre, quindi è codice.

**Un difetto del banco, prima che dei modelli.** Per tre esecuzioni
`gpt-oss-20b` ha girato con 8.192 token di contesto invece dei 131.072 che
regge, perché LM Studio lo aveva caricato così. Sforando non arriva un errore
leggibile ma una risposta malformata, e il confronto fra modelli ne è stato
falsato senza che si vedesse. È lo stesso difetto che nella Fase 3 aveva fatto
fallire in silenzio 44 sorgenti su 215. Ora l'avvio legge la finestra davvero
caricata, `/health` la espone, e la misura si ferma invece di partire.

**Cosa la misura non dice.** Se la prosa sia buona, se il tono regga con chi è
spaventato, se un'affermazione sia clinicamente fuorviante. Quelli li giudica
una persona, e per questo il rapporto riporta il testo di ogni risposta.

### Cosa ha detto la Fase 6 (18 settembre 2026)

Quindici casi con lo strumento atteso dichiarato — nove in cui serve, sei in
cui non serve — contro il registro vero delle sperimentazioni. Tre esecuzioni
di `python -m app.agent misura`, rapporto in `misure/strumenti-gpt-oss-20b.md`.

**Sulla selezione, l'ipotesi regge.**

| | giro 1 | giro 2 | giro 3 |
|---|---|---|---|
| selezione corretta | 12/15 | 13/15 | 12/15 |
| chiamate dove l'atteso era nessuno | 0 | 0 | 0 |
| codici inventati | 0 | 0 | 0 |

**Sei casi su sei, tre volte su tre, in cui non chiamare era la risposta
giusta.** È il numero che conta di più, perché è il criterio che questo
progetto si era dato: si dà uno strumento a un modello solo dove non chiamarlo
è una risposta possibile. Su quello il modello non sbaglia mai.

Due avvertenze sulla stessa tabella. La selezione oscilla fra 80% e 87% **e la
soglia è 80%**: un verdetto preso su un giro solo, al confine, non è un
verdetto. E i due casi sui centri specializzati falliscono in tutte e tre le
esecuzioni — non è rumore, è che la wiki ha pagine sui centri e il modello le
trova sufficienti.

**Ma la misura ha promosso una risposta falsa, e questo conta più del resto.**

Alla domanda «ci sono studi per il glioblastoma con MGMT non metilato?» il
modello ha chiamato lo strumento giusto e poi ha scritto che cinque studi hanno
come criterio di inclusione «pazienti con MGMT non metilato». Nessuno dei
cinque nomina MGMT: nei diciassette studi aperti sono tre, e nessuno dei tre
esclude i non metilati — NCT06113705 dice «methylated or unmethylated».

Le prime tre soglie erano tutte rispettate mentre quella risposta usciva:
gli indirizzi erano autentici e leciti, il registro li aveva appena
consegnati, ed è falsa l'affermazione su cosa contengono. La verifica delle
citazioni non può vederlo. Da qui la quarta soglia — **zero risposte a cui
manca ciò che i dati dicono** — e il primo verdetto: *l'ipotesi non passa, non
per la selezione, ma per ciò che il modello fa con un risultato lungo.*

**La separazione che ne seguiva non era fra orchestratore e advisor.** Era fra
decidere e filtrare:

- **scegliere se interrogare un registro** dipende da cosa la persona ha
  scritto, non chiamarlo è una risposta possibile, e il modello lo fa bene:
  resta suo;
- **selezionare le voci di un elenco che contengono un termine** non è un
  giudizio. È un filtro su testo, il codice lo fa senza sbagliare, e il modello
  lo fa inventando attribuzioni con URL autentici accanto: passa al codice.

È la stessa frontiera della Fase 4, trovata di nuovo un livello più in là.
Allora era «quali pagine recuperare», oggi è «quali voci di un risultato
riguardano la domanda». La regola generale che ne esce vale per entrambe:
**al modello si lascia ciò che dipende dal senso della domanda, al codice ciò
che dipende dal contenuto dei dati.**

### Spostato il filtro, l'ipotesi passa (20 settembre 2026)

Il filtro è passato al codice: la riduzione riceve la domanda, sceglie i
termini che distinguono alcune voci dalle altre, **consegna solo quelle** e
dichiara in una frase cosa ha selezionato e cosa no. Due esecuzioni di
seguito, tutte e cinque le soglie rispettate:

| | prima del filtro · 3 giri | dopo il filtro · 3 giri |
|---|---|---|
| selezione corretta | 12, 13, 12 su 15 | **14, 13, 12 su 15** |
| chiamate non richieste | 0, 0, 0 | 0, 0, 0 |
| codici inventati | 0, 0, 0 | 0, 0, 0 |
| conteggi ricavati | — | 0, 0, 0 |
| risposte senza ciò che i dati dicono | 2, 1, 2 | **0, 0, 0** |

> **L'ipotesi del modello unico passa la Fase 6.** Un modello locale da venti
> miliardi di parametri sceglie quando interrogare un registro, e riferisce
> fedelmente un risultato — **purché il risultato sia già la risposta.**

**Quello che è servito non è stato tarare il modello.** È stato togliergli
lavoro, e ci sono voluti tre tentativi perché ogni volta ne restava un pezzo:

1. filtro nel codice, ma l'elenco intero allegato sotto: è andato a pescare lì
   e ha appaiato il numero di una voce al nome di un'altra;
2. selezione che elencava i nomi e contava le voci: alla domanda «quanti studi
   sulla lomustina?» ha risposto «2», che era il numero delle voci;
3. selezione che ripeteva righe già presenti: righe doppie, appaiamento
   sbagliato di nuovo.

**Il principio che ne esce.** Spostare una decisione al codice non basta: il
codice deve consegnare la risposta **nella forma in cui va letta, e nient'altro
accanto**. Ogni cosa che resta da mettere insieme — un nome e un numero su
righe diverse, due copie della stessa voce, l'elenco completo sotto la
selezione — è un posto dove si sbaglia.

**Cosa resta aperto.** I due casi sui centri specializzati sbagliano ancora in
quasi tutte le esecuzioni: la wiki ha pagine sui centri e il modello le trova
sufficienti. E la selezione oscilla fra **80% e 93%** su quindici casi, con la
soglia a 80: tre giri di fila la rispettano, ma il peggiore la tocca appena, e
un giro solo non decide. Il banco va eseguito più volte, e il rapporto riporta
l'ultimo — quello in `misure/` è a 12 su 15.

**Un errore del banco, prima che del modello.** Due casi dichiaravano un
numero atteso — 84 studi sulla lomustina, 381 sulla temozolomide — preso dai
dati del 18 settembre. Il 20 il registro chiamava lo stesso gruppo «Fluzoparib
with Temozolomide: 323», e il banco accusava il modello di un difetto del
server. Un valore atteso appuntato a dati che cambiano misura i dati: al suo
posto c'è un controllo che regge, **zero conteggi ricavati** — un numero che la
risposta dichiara e che non compare in ciò che ha ricevuto è stato sommato,
contato o ricordato.

## Conoscenza: la LLM wiki

Si adotta il pattern *LLM wiki* di Andrej Karpathy
([gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)),
non una sua versione ridotta. Il gist è un saggio, dichiaratamente astratto:
non c'è nulla da installare, si adotta la struttura e si scrive il proprio
schema di dominio.

La differenza sostanziale rispetto a un semplice specchio del sito: la wiki non
è una copia degli articoli, è **conoscenza distillata che si accumula**. Una
fonte nuova non diventa una pagina nuova, viene integrata nelle pagine che già
esistono.

### Tre livelli

| Livello | Contenuto | Chi lo scrive |
|---|---|---|
| **Sorgenti grezze** | Articoli del sito, guide PDF. Immutabili. | Nessuno: si importano e non si toccano |
| **Wiki** | Pagine per entità e concetti, indice, log | L'LLM, in ingest |
| **Schema** | Convenzioni della wiki: struttura, nomi, citazioni, contraddizioni | Noi, e si evolve con l'uso |

Le pagine sono per **entità e concetti**, non per articolo: `temozolomide`,
`ttfields`, `mgmt-metilato`, `resezione`, `centri-italia`. È ciò che le persone
chiedono davvero; nessuno cerca "articolo numero 337".

### Tre operazioni

- **Ingest** — l'LLM legge una sorgente, aggiorna le pagine pertinenti, l'indice
  (`index.md`) e il log (`log.md`). Una sorgente tocca tipicamente 10-15 pagine.
- **Query** — l'agente cerca nella wiki e risponde con citazioni. È l'operazione
  che serve il chatbot.
- **Lint** — passata periodica di salute: contraddizioni fra pagine, **claim
  superati da fonti più recenti**, pagine orfane, cross-reference mancanti,
  concetti importanti senza pagina.

### Perché il lint è la parte che non si può saltare

Il sito pubblica da anni le "Novità della Ricerca" bimestrali. Uno specchio 1:1
con ricerca lessicale tratta il post del 2019 su uno studio di fase II e quello
del 2024 sul fallimento della fase III come documenti equivalenti, e a un
paziente può servire il primo. È il modo più realistico in cui questo sistema
fa danno. Il lint sui claim superati è la difesa, e per questo è una fase della
roadmap, non una manutenzione opzionale.

### Due aggiunte al pattern, perché qui ci sono pazienti

1. **Ogni affermazione nella wiki porta la citazione alla sorgente grezza**, e
   il livello grezzo resta interrogabile. Una pagina distillata è scritta da un
   LLM: senza ancoraggio verificabile, la distillazione è una fabbricazione ben
   impaginata.
2. **La distillazione è offline e lavora su contenuti pubblici del sito**, mai
   su dati dei pazienti. Lì si può usare un modello grande senza questioni
   GDPR. Il runtime resta locale. Sono due decisioni separate e vanno tenute
   separate.

### Ricerca

Ricerca **lessicale BM25** sulle pagine della wiki, implementata nel progetto,
senza embedding e senza database vettoriale: la citazione è la pagina reale,
non c'è nulla da reindicizzare e nessun dato esce dal server. Karpathy suggerisce
di dotarsi di una ricerca dedicata oltre il centinaio di sorgenti: il punto va
riconsiderato quando la wiki distillata supera quella soglia, e la distillazione
riduce di molto il numero di pagine rispetto alle 531 del sito.

Il costo accettato: la ricerca lessicale non coglie i sinonimi. Si compensa con
l'indice — l'agente vede di cosa parla la wiki prima di cercare — e, se servirà,
con un'espansione dei termini.

## Framework agentico: aisuite, dove conviene

[aisuite](https://github.com/andrewyng/aisuite) (MIT) è **ammessa** nella
**pipeline della conoscenza e nella valutazione**, non nella chat. Ammessa, non
obbligatoria: si usa quando porta qualcosa, non per rispettare una casella.

Il suo livello agentico — `Agent`/`Runner`, loop automatico con `max_turns`,
toolkit `files` e `git`, tool policy con approvazione, artifact e tracing — è
calibrato sul lavoro multi-passo e pesante su file, da supervisionare, su una
wiki che è un repository git. Gira offline su contenuti pubblici, dove il
supporto multi-provider è un vantaggio reale.

**Cosa ha detto la Fase 3, che l'aveva prescritta.** L'ingest è stato scritto
sul nostro client OpenAI-compatible, e non è stato un ripiego: il controllo
diretto sul prompt, sul budget di token e sugli errori restituiti in streaming
è servito davvero. Un intero giro di distillazione è fallito in silenzio perché
LM Studio segnala gli errori dentro lo stream con HTTP 200, e la correzione è
stata possibile perché il client era nostro. Il costo per sorgente è stato
dimezzato riscrivendo come si compone il prompt: due interventi che passano
esattamente dove un framework mette la sua astrazione.

Resta candidata dove quel controllo non serve e i toolkit pesano: la
valutazione delle conversazioni della Fase 10, il confronto fra modelli della
Fase 13.

**Regola di confine:** aisuite è ammessa dove un errore produce una pagina di
wiki sbagliata che un umano rivede. Non è ammessa dove un errore raggiunge un
paziente in tempo reale.

Nel percorso della chat resta il client OpenAI-compatible scritto da noi, per
tre ragioni concrete:

- lo **streaming dentro un run dell'agente non è documentato** in aisuite, e
  `Runner.run()` restituisce `result.final_output`. La UX del widget è
  token-per-token con gli stati degli strumenti: è un requisito duro;
- i toolkit `shell()` e `git()` non devono nemmeno essere installati in un
  servizio esposto ai pazienti;
- lo state store su Postgres contraddice il "nessun database" di questo
  progetto.

## Strumenti MCP

I server sono dichiarati in un file di configurazione, non nel codice:
aggiungere uno strumento è una voce JSON. I tool sono esposti al modello con
nome qualificato `<server>__<tool>` per evitare collisioni. Un server
irraggiungibile viene segnalato ma non impedisce all'agente di funzionare con
gli altri.

## Widget

| Scelta | Perché |
|---|---|
| TypeScript + Vite, bundle IIFE unico | Il sito lo include con un solo `<script>`, senza build step lato WordPress. |
| Nessun framework (no React, no jQuery) | Deve convivere con qualsiasi tema e con altre applicazioni. |
| Shadow DOM | Isola completamente stili e markup dal CSS del sito ospite. |
| Streaming SSE | La risposta compare mentre viene generata; le attese sui registri sono di secondi. |

## Cruscotto di amministrazione

Interfaccia interna per amministrare le installazioni, leggere le statistiche e
rivedere le conversazioni (Fase 10). Tre vincoli che non discendono da quelli
del widget:

- **Autenticazione vera.** Il token pubblico delle installazioni identifica un
  sito, non autorizza una persona. Il cruscotto legge conversazioni di
  pazienti: richiede credenziali reali, sessione e disconnessione.
- **Il modello che valuta le conversazioni sta in Europa.** La valutazione
  assistita da LLM darebbe in pasto a un modello ciò che i pazienti hanno
  scritto: testo libero di natura sanitaria, che la redazione dei contatti non
  rende anonimo. Vale la stessa regola del runtime, non quella della
  distillazione della wiki, che invece lavora su contenuti pubblici.
- **La valutazione propone, non decide.** Produce un giudizio che un umano
  rivede. Nessuna conversazione viene classificata, nascosta o archiviata
  automaticamente sulla base del parere di un modello.

Il divieto di framework frontend riguarda il widget, che deve convivere con
temi altrui: non si estende automaticamente al cruscotto, che è interno. La
scelta si fa nella sua fase, non adesso.

## Dati e privacy

- Log delle conversazioni in **JSONL, un file al giorno**: append-only,
  leggibile con `jq` o pandas, cancellabile per data.
- **Nessun IP, nessun cookie, nessun identificativo persistente.** L'id di
  sessione nasce nel browser e muore con la scheda.
- Redazione di email, telefoni e codici fiscali **prima** della scrittura su
  disco.
- Retention applicata all'avvio, non solo documentata.
- Nessun database: introdurne uno richiede una decisione esplicita.

## Deploy

Server europeo già in uso per i servizi del sito, dietro reverse proxy, con
**Docker**: un contenitore per pack, la stessa immagine per tutti, con
`PACK_DIR`, `.env` e `logs/` montati da fuori. Deciso da Roberto il 23
novembre 2026, al posto di systemd. Il modello gira sulla stessa
infrastruttura o su un host europeo dedicato. Nessun dato di conversazione
lascia l'Europa.

## Vincolo trasversale: motore e pack

Il motore non contiene stringhe, prompt, regole o nomi legati al glioblastoma.
Tutto ciò che è specifico del dominio vive in un pack. Una funzionalità che non
si può configurare per un secondo dominio non è finita.

## Fuori dallo stack

Da non introdurre senza revisione: database vettoriali, framework di
orchestrazione agentica nel percorso della chat (LangChain, LlamaIndex, e
aisuite stessa), framework frontend nel widget, SDK proprietari di singoli
fornitori di modelli, servizi di analytics di terze parti.

L'unica eccezione è aisuite nella pipeline offline della conoscenza e nella
valutazione, alle condizioni della regola di confine sopra — dove è ammessa,
non imposta.
