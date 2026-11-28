<img src="docs/immagini/knobot.svg" alt="" width="72" height="72">

# knobot

**Un chatbot che risponde solo da ciò che può dimostrare.**

knobot è un motore per costruire assistenti conversazionali sopra i contenuti
di un'organizzazione: il sito, i documenti, i registri che già pubblica. Non
è un modello che «sa tutto», e non è una ricerca che incolla pezzi di testo.
Unisce tre idee:

- **una LLM wiki:** la conoscenza distillata in pagine, una per argomento,
  ognuna con le sue fonti;
- **un agente misurato:** il modello decide solo dove una decisione serve
  davvero, e il codice fa il resto;
- **strumenti MCP:** il chatbot interroga fonti vive, come un registro o un
  database, quando la risposta non sta nelle pagine.

Il nome viene da *knowledge bot*.

---

## La filosofia

### 1. Una wiki, non un mucchio di frammenti

Il modo più diffuso di dare conoscenza a un chatbot è il RAG:
- si spezzano i documenti in frammenti;
- si cercano i più simili alla domanda;
- si incollano nel prompt.

Funziona, ma il modello riceve pezzi senza contesto, ripetuti, a volte in
contraddizione, e deve ricomporli a ogni domanda.

knobot fa il lavoro una volta sola, prima: un modello **legge le sorgenti e
scrive una wiki**.
- Una pagina per ogni entità o concetto: una persona, un trattamento, un
  servizio, un'idea.
- Ogni pagina ha le sue sezioni, i rimandi alle altre pagine e la citazione
  alla fonte originale.
- La wiki si mantiene nel tempo: quando una sorgente cambia, si ridistilla
  solo ciò che serve.
- I controlli dicono cosa non torna: rimandi rotti, pagine orfane,
  affermazioni che una fonte più recente ha superato.

È l'idea della *LLM wiki*: la conoscenza diventa un artefatto che si può
leggere, rivedere con `git diff` e correggere a mano. Non è un indice
vettoriale che nessuno apre.

**C'è un momento in cui decide una persona.** Prima di scrivere le pagine il
motore propone una mappa, e la mappa si rilegge. Si decide cosa ci sarà nella
wiki, non cosa ha deciso il modello.

### 2. Nessuna affermazione senza una fonte

Ogni risposta cita le pagine da cui viene, e **il motore lo controlla prima
di mostrarla**.
- Il testo del modello si accumula, non si mostra mentre arriva.
- Si verifica che ogni citazione punti a una pagina davvero letta in quel
  turno.
- Se non regge, si chiede una correzione. Se non regge ancora, chi scrive
  legge un ripiego onesto, scritto da chi gestisce il chatbot, al posto di
  una risposta inventata.

Se la risposta non c'è, il chatbot lo dice. È una risposta anche quella.

### 3. Agentico, ma solo dove serve

Un agente che decide tutto è un agente che sbaglia in modi imprevedibili.
Misurando, si è visto che un modello locale lasciato libero di navigare la
wiki leggeva una pagina sola dove cinque erano pertinenti. Bastava togliergli
quella decisione.
- **Le pagine le recupera il codice:** una ricerca lessicale BM25 sulle
  sezioni della wiki, deterministica e misurabile.
- **Il modello decide solo dove non decidere è una risposta possibile:**
  chiamare o no uno strumento. Lo decide in una chiamata dedicata, prima di
  vedere le pagine, leggendo le schede degli strumenti.
- **O lo strumento o la wiki**, mai tutti e due insieme: una domanda sugli
  studi aperti oggi non si mescola con una pagina che racconta uno studio di
  due anni fa.
- **La lingua la riconosce il codice.** Chi scrive in un'altra lingua riceve
  la risposta nella sua lingua. La ricerca si fa nella lingua della wiki,
  dopo una traduzione della domanda.

Ogni scelta di questo tipo nasce da una misura su casi reali, non da un'idea.

### 4. Strumenti MCP, con le istruzioni accanto

Un chatbot che deve dire «quali studi sono aperti adesso» non può rispondere
da una pagina scritta mesi fa. Serve una fonte viva.

knobot parla il **Model Context Protocol** (`stdio`, SSE, HTTP in streaming).
Aggiungere un server è una voce in `mcp_servers.json`, o un modulo nel
cruscotto. Per ogni strumento il pack scrive una **scheda**:
- **quando chiederlo:** il modello la legge per scegliere;
- **cosa fare del risultato:** come riportarlo, cosa non dire;
- **gli argomenti fissi:** quelli che il modello non deve inventare, per
  esempio il paese;
- **la riduzione:** risultati da centomila caratteri diventano poche migliaia
  di righe leggibili, filtrate con la domanda. È il codice a selezionare, non
  il modello a contare;
- **il divieto, con il motivo:** uno strumento che manderebbe dati dove non
  devono andare resta spento, e il file dice perché.

Ogni sito che incorpora il chatbot può avere i suoi strumenti ammessi. Le
**azioni** che agiscono fuori, come mandare un'email, non partono mai da
sole: il modello prepara un modulo, la persona lo controlla e lo conferma.

### 5. Un motore, molti chatbot

Tutto ciò che è di un dominio sta in un **pack**, in un repository suo:
- le sorgenti e la wiki;
- il prompt e le regole;
- gli strumenti;
- i testi e l'aspetto del widget.

Il motore non conosce nessun dominio, e c'è un controllo che lo garantisce:
le parole che il pack dichiara come sue non devono comparire nel codice del
motore. Un secondo chatbot è un secondo pack, non un fork.

### 6. Le persone prima dell'efficienza

- **Guardrail del pack**, ognuno con i casi che lo provano. Per esempio, chi
  descrive un'emergenza viene indirizzato al numero di emergenza prima di
  ogni altra cosa.
- **Avvisi per chi scrive**, come chiedono l'AI Act (articolo 50) e la legge
  italiana sull'intelligenza artificiale (legge 132/2025):
  - che parla con un'intelligenza artificiale, che può sbagliare;
  - dove girano i modelli, letto dai profili;
  - cosa succede a ciò che scrive.

  Il cruscotto dice cosa manca prima di pubblicare.
- **Niente profilazione:**
  - nessun cookie;
  - nessun indirizzo IP nel registro;
  - un identificativo di sessione che sparisce chiudendo la scheda;
  - email e telefoni tolti prima di scrivere su disco.
- **I dati dove devono stare.** Qualsiasi modello compatibile con le API di
  OpenAI: un servizio europeo, il proprio server, LM Studio sul portatile.
  Cambiarlo è una riga.

### 7. Si misura, non si spera

- **Un banco di prova per ogni pack:** domande vere, con cosa ci si aspetta.
  Lo si lancia a ogni cambio di modello o di prompt.
- **La valutazione delle risposte:** un modello giudice rilegge le
  conversazioni scelte e dice dove la risposta non regge.
- **I contenuti mancanti:** le domande rimaste senza risposta diventano
  l'elenco di ciò che il sito dovrebbe raccontare.
- **I tempi di ogni passo**, per sapere dove va il tempo prima di decidere
  come ridurlo.

---

## Com'è fatto

```
 sito, sitemap, PDF ──► sorgenti ──► distillazione ──► LLM wiki (pagine + mappa)
                                                            │
 domanda ──► lingua ──► scelta: strumento o wiki? ──────────┤
                              │                             ▼
                              ▼                    recupero BM25 delle sezioni
                     server MCP (scheda,                    │
                     riduzione, filtro)                     │
                              └──────────► risposta ◄───────┘
                                              │
                                  verifica delle citazioni
                                              │
                                   widget (SSE, a pezzi)
```

| Parte | Cosa fa |
|---|---|
| **Sorgenti** | WordPress (REST), sitemap, elenchi di indirizzi, PDF pagina per pagina. Pulizia del testo, provenienza fino alla pagina esatta, sincronizzazione incrementale |
| **LLM wiki** | Mappa, distillazione, compressione delle sezioni lunghe, indice, controllo e lint. File Markdown nel pack, leggibili e versionabili |
| **Agente** | Lingua, scelta dello strumento, recupero, scrittura, verifica delle citazioni, ripiego. Un turno è una sequenza di passi misurati |
| **Strumenti** | Client MCP per `stdio`, SSE e HTTP in streaming. Schede, riduzione, filtri, divieti, strumenti per installazione, azioni con conferma |
| **Modello** | Profili per nome, un modello per il chatbot e uno per la wiki, ragionamento acceso o spento per compito, nuovi tentativi quando il servizio è occupato |
| **Widget** | Uno script solo, in uno shadow DOM che il tema del sito non tocca. Accessibile da tastiera e con gli screen reader. Mostra i passi dell'attesa, la pagina «Informazioni e privacy» e il pollice su o giù |
| **Cruscotto** | Configurare, provare e misurare senza toccare file: testi, prompt, regole, sorgenti, wiki, modello, strumenti, conversazioni, statistiche, valutazione, richieste degli interessati |
| **Registro** | Un file JSONL al giorno, senza contatti, conservato per un numero di giorni scelto. Export e cancellazione per chi ne fa richiesta |

**Lo stack:**
- il backend: Python 3.11, FastAPI, httpx, l'SDK ufficiale MCP, Jinja2 per
  il cruscotto;
- il widget: TypeScript senza framework, un bundle solo;
- **nessun SDK di nessun fornitore di modelli.** Le scelte e il loro perché
  stanno in [specs/tech-stack.md](specs/tech-stack.md).

---

## Provarlo in locale

Servono Python 3.11, [uv](https://docs.astral.sh/uv/), Node e un modello
raggiungibile, per esempio LM Studio.

```bash
uv sync
```

```bash
npm --prefix widget ci && npm --prefix widget run build
```

```bash
cp .env.example .env
```

Nel `.env` si sceglie il pack e il profilo del modello:

```bash
PACK_DIR=packs/esempio
MODELLO=locale
```

```bash
.venv/bin/python -m uvicorn backend.app.main:app --port 8000
```

Poi:
- `http://localhost:8000/health` dice quale pack e quale modello rispondono;
- il cruscotto è su `http://localhost:8000/admin`. Le credenziali le prepara

  ```bash
  .venv/bin/python -m backend.app.admin password
  ```

- nel cruscotto, «Pagina di prova» mostra il widget su una pagina finta.

I test non chiedono né un modello né la rete:

```bash
.venv/bin/python -m pytest backend/tests -q
```

## Un chatbot nuovo

Si parte da `packs/modello`, un pack vuoto e generico. Le parti da riempire
sono segnate fra `[[` e `]]`. Poi si dichiarano le sorgenti, si distilla la
wiki, si scrivono i guardrail e i casi del banco. Passo per passo:
[docs/nuovo-pack.md](docs/nuovo-pack.md).

`packs/esempio` è un pack inventato, di un'associazione di apicoltori. Mostra
un esempio di ogni cosa, ed è il pack dei test.

## In produzione

Un contenitore Docker per chatbot, con la stessa immagine, dietro un reverse
proxy. Il contenitore parte vuoto:
- la configurazione si fa **dal browser**, con un codice d'accesso scritto
  nel log del servizio;
- il pack, con la sua wiki già distillata, si prepara sul proprio computer e
  si carica come archivio.

Passo per passo: [docs/installazione.md](docs/installazione.md).

## La documentazione

| Documento | Di cosa parla |
|---|---|
| [docs/nuovo-pack.md](docs/nuovo-pack.md) | Costruire un chatbot: pack, sorgenti, wiki, guardrail, strumenti, misura |
| [docs/strumenti.md](docs/strumenti.md) | I server MCP e le azioni |
| [docs/cruscotto.md](docs/cruscotto.md) | Ogni pagina del cruscotto |
| [docs/installazione.md](docs/installazione.md) | Docker su un VPS, con Nginx Proxy Manager |
| [docs/wordpress.md](docs/wordpress.md) | Il widget in un sito WordPress |
| [docs/registro.md](docs/registro.md) | Cosa si registra delle conversazioni, e cosa no |
| [docs/sse-contract.md](docs/sse-contract.md) | Il contratto degli eventi fra backend e widget |
| [specs/mission.md](specs/mission.md) | Perché esiste il progetto |
| [specs/tech-stack.md](specs/tech-stack.md) | Le decisioni tecniche, e le misure da cui vengono |
| [specs/roadmap.md](specs/roadmap.md) | Cosa è fatto e cosa resta |

## Come è stato costruito

Una fase per volta, con un approccio *spec-driven*:
- prima i requisiti;
- poi il piano;
- poi l'implementazione, a gruppi che si provano e si committano da soli;
- infine la validazione.

Le decisioni importanti hanno sempre il loro perché scritto accanto: nei
commenti del codice, nella spec, nel pack. Un commento in knobot spiega
perché il codice è così, spesso con il caso vero che l'ha reso necessario.

Il primo chatbot costruito con knobot risponde sui tumori cerebrali per
un'associazione di pazienti, dove una risposta sbagliata costa più di una
risposta mancata. Da lì vengono le regole più severe del motore.

## Licenza

[MIT](LICENSE): si può usare, modificare e ridistribuire, anche in un
prodotto chiuso, purché resti l'avviso di copyright. I pack e i loro
contenuti hanno i loro proprietari e le loro licenze.
