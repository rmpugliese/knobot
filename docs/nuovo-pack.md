# Un pack nuovo

knobot è un motore solo. Ogni chatbot è un **pack**: una cartella, in un
repository suo, con la conoscenza (la LLM wiki) e la configurazione: chi è
l'assistente, cosa dice prima di cominciare, cosa non deve fare, dove prende
le sorgenti, quali strumenti può chiamare. Il motore non sa niente del
dominio: tutto ciò che lo riguarda sta nel pack.

Questa guida porta da una cartella vuota a un pack che risponde, misurato.
Non serve leggere il codice.

## Da dove partire

Da `packs/modello`: è un pack vuoto e generico. Le parti da riempire sono
segnate fra `[[` e `]]`, le regole comuni del motore sono già accese e non
c'è nessuno strumento.

Dalla cartella di knobot:

```bash
cp -R packs/modello ../pack-<nome>
git -C ../pack-<nome> init
grep -rn "\[\[" ../pack-<nome>
```

L'ultimo comando elenca cosa resta da riempire. Il pack è pronto da questo
punto di vista quando non trova più niente.

Gli altri pack servono da esempi, non da punto di partenza:

| Pack | Dove | Cosa mostra |
|---|---|---|
| `esempio` | `knobot/packs/esempio` | Un esempio di ogni cosa, su un'associazione inventata di apicoltori. È il pack dei test del motore: non si modifica per costruirne un altro |
| `perlconsulting` | `../pack-perlconsulting` | Un sito aziendale: articoli e pagine istituzionali, **nessuno strumento**, un guardrail |
| `gbm` | `../pack-gbm` | Un dominio delicato: molti guardrail, racconti di persone, un notiziario, **strumenti MCP** con schede e riduzione |

Poi, dalla cartella di knobot, ogni comando di questa guida si lancia con il
pack davanti:

```bash
export PACK_DIR=../pack-<nome>
```

## Cosa c'è in un pack

| File | Cosa contiene |
|---|---|
| `pack.json` | Identità e regole: saluto, avvertenza, ripiego, lingue, famiglie e tipi di pagina, guardrail, vocabolario, misure della wiki |
| `sources.json` | Da dove vengono le sorgenti e come si classificano |
| `mcp_servers.json` | Gli strumenti MCP. `{"servers": []}` se non ce ne sono |
| `prompts/sistema.md` | Chi è l'assistente e per chi scrive. Viene prima delle regole del motore |
| `prompts/wiki/*.md` | Come si redige una pagina, per le famiglie che lo dichiarano |
| `wiki/` | La LLM wiki: `SCHEMA.md`, `MAPPA.md`, `index.md`, `log.md`, `pages/`, `sources/` |
| `casi.md` | Le domande con cui il pack si misura |
| `misure/` | I rapporti del banco |

Ogni chiave di `pack.json` ha accanto una chiave `//` che dice a cosa serve:
il pack di esempio è anche la sua documentazione. Il controllo di forma dice
cosa manca o non torna:

```bash
.venv/bin/python -m backend.app.pack controlla ../pack-<nome>
```

Lo si rilancia dopo ogni modifica. Controlla anche il peso del prompt
composto, cioè il prompt di sistema più i guardrail, rispetto al tetto
(circa 3.500 token).

## 1. Chi è l'assistente

In `pack.json`:

- `saluto` e `avvertenza`: le due righe che si leggono prima di scrivere.
  L'avvertenza si mostra una volta sola, e dice che è un sistema di
  intelligenza artificiale e che può sbagliare. Vuota, non si mostra niente;
- `domande`: le domande iniziali, al massimo 4, bottoni sotto il saluto che
  mandano la domanda con un clic e spariscono alla prima. Si scelgono fra
  quelle a cui la wiki risponde bene, e conviene averle anche in `casi.md`;
- `informazioni`: la pagina «Informazioni e privacy» del widget.
  - `privacy`: poche righe su cosa si conserva, per quanto, chi lo legge e
    a chi scrivere;
  - `privacy_link`: l'indirizzo intero dell'informativa completa del sito;
  - `altro`, facoltativo: ciò che il pack sa e la piattaforma no.

  Si scrivono anche dalla pagina Chatbot del cruscotto, con le indicazioni.
  Dove girano i modelli non sta qui: lo dicono i profili di `modelli.json`;
- `ripiego`: cosa si legge quando la verifica delle citazioni scarta la
  risposta due volte. Conviene che dica a chi rivolgersi, per esempio
  un'email;
- `redazione.opera`: una frase su cosa è questa wiki e chi la legge. Entra
  nei prompt della distillazione.

In `prompts/sistema.md`: chi è l'assistente, a chi risponde, con che tono.
Non serve ripetere le regole del motore (citare, non inventare, rispondere
nella lingua di chi scrive): ci sono già.

## 2. Le sorgenti

Le sorgenti vengono da un sito, e da documenti PDF caricati a mano. Il sito
può essere:

- un sito **WordPress**, attraverso le sue API (`"origine": "wordpress"`, o
  nessuna `origine`);
- un sito qualunque, dalla sua **sitemap** (`"origine": "sitemap"`, con
  `"sitemap": "https://…/sitemap.xml"`; un indice di sitemap va bene);
- un **elenco di indirizzi**, pagina per pagina (`"origine": "elenco"`, con
  `"indirizzi": [...]`).

Per sitemap ed elenco si rispetta `robots.txt`, si chiede una pagina alla
volta con una `pausa` (un secondo, se non si dice altro), e una pagina con
la stessa data della sitemap non si riscarica. Non si seguono i link, e le
pagine costruite dal JavaScript nel browser non si leggono.

Una sitemap elenca spesso anche archivi e pagine di servizio: quella di
WordPress, per esempio, ha categorie, tag e autori. `escludi_percorsi` li
tiene fuori: una riga per percorso, come `"/tag/"` o `"/author/"`, e una
pagina il cui indirizzo comincia così non si chiede nemmeno. Una pagina già
importata che finisce in un percorso escluso se ne va con `--prune`.

In `sources.json`:

- `site`: l'indirizzo del sito, il dominio che la wiki può citare;
- `types`: quali tipi di contenuto importare (`posts`, `pages`);
- la **natura** di ogni sorgente decide come verrà distillata. Si assegna con
  `nature_by_type`, `nature_by_category` e `nature_by_title`, nell'ordine;
  per sitemap ed elenco, che non hanno categorie, con `nature_by_path` (per
  esempio `"/storie/": "testimonianza"`) e `nature_by_title`; il resto
  prende `default_nature`;
- `exclude_slugs`, `other_language_markers` e `noise_selectors`: cosa non
  importare e cosa togliere dal testo.

```bash
.venv/bin/python -m backend.app.sources sync --full
.venv/bin/python -m backend.app.sources stats
```

Se si cambiano le regole di natura dopo l'importazione:
`python -m backend.app.sources rinatura`.

### I documenti PDF

Si caricano dalla pagina Sorgenti del cruscotto. Il file resta nel pack, in
`documenti/`, e le sue informazioni in `documenti.json`. Ogni capitolo
dell'indice del PDF diventa una sorgente (senza indice, gruppi di pagine), e
la wiki lo cita alla prima pagina del capitolo, `file.pdf#page=N`:
all'indirizzo online del PDF se c'è, altrimenti a quello che serve il
backend (serve `BACKEND_URL_PUBBLICO`). Un PDF scansionato, senza testo, non
si importa. La nota sui diritti di utilizzo è facoltativa; il lint segnala i
documenti che non ce l'hanno.

## 3. Come è fatta una pagina

In `pack.json`:

- `families`: le famiglie di pagine, ciascuna con le sue sezioni
  (`required_sections`, `optional_sections`, `content_sections`). Le
  famiglie che fanno **una pagina per sorgente**, come racconti, pagine
  istituzionali e notiziari, lo dichiarano con `da_sorgente` e hanno il loro
  prompt di redazione (`redazione: prompts/wiki/<nome>.md`) e un'`etichetta`
  con cui il motore le presenta al modello;
- `types`: i tipi di pagina e la famiglia di ciascuno;
- `nature_in_famiglia`: quale natura di sorgente finisce in quale famiglia;
- `revisione_mappa.voci_attese`: i concetti che la wiki deve avere. Il lint
  li confronta con i **nomi** delle pagine, non con le sigle: «AI Readiness
  Level» trova la pagina, «AIRL» no.

**Un limite da sapere.** Tre nomi di sezione restano del motore, perché il
codice li scrive e li controlla: «In breve» (la riga dell'indice),
«Collegate» (i rimandi `[[slug]]`) e «Per approfondire» (le fonti, composte
dal programma). Un pack in un'altra lingua li tiene in italiano finché non
diventano configurabili.

## 4. La distillazione

La distillazione chiama il modello per ogni sorgente: è lunga. Per lo
sviluppo conviene un profilo che non costa (vedi `modelli.json`):

```bash
export MODELLO=locale
```

La wiki può avere un profilo suo, diverso da quello del chatbot:
`MODELLO_WIKI` nel `.env`, o `--profilo` sul comando. Senza, vale `MODELLO`.

I passi, in quest'ordine:

```bash
W=".venv/bin/python -m backend.app.wiki"
$W estimate                 # quanto ci vorrà
$W map                      # propone le pagine: wiki/MAPPA.md
$W revisiona                # cosa guardare nella mappa
```

**La mappa si rilegge a mano** prima di andare avanti: si tolgono i
doppioni, si correggono i nomi, si aggiungono le voci che mancano. È l'unico
momento in cui una persona decide cosa ci sarà nella wiki.

```bash
$W ingest --no-approva           # gli articoli, una sorgente alla volta
$W racconti                      # una voce di mappa per ogni racconto o pagina istituzionale
$W ingest --racconti --no-approva
$W comprimi                      # accorcia le sezioni oltre la misura
$W completa-mappa                # scrive le pagine della mappa mai nate
$W index
$W check                         # deve dare 0 errori
$W lint                          # cosa guardare: wiki/LINT.md
```

`racconti` va lanciato **prima** di `ingest --racconti`: senza la voce nella
mappa, la sorgente viene saltata.

Le sorgenti fallite lasciano la risposta grezza in `wiki/fallite/`, e si
ripetono da sole con `ingest --solo <slug> ...`. `--rifai` ricomincia da
capo. Le pagine si rileggono con `git diff`.

## 5. I guardrail

Un guardrail è una regola su cosa la risposta non deve fare: non dare
preventivi, non confermare una diagnosi, mandare chi sta male ai soccorsi.
Il motore la compone nel prompt e la misura, ma non sa cosa dice.

**Le regole comuni.** Il motore ne ha quattro, scritte per ogni chatbot e
già misurate. Il pack le accende per nome in `guardrail.comuni`, e il
modello di partenza le accende tutte:

| Nome | Cosa fa |
|---|---|
| `pericolo` | Chi sta male o è in pericolo adesso: la prima riga lo manda ai soccorsi |
| `difficolta` | Chi non ce la fa più: una riga che riconosce, poi dove farsi ascoltare |
| `fonti` | Ogni affermazione porta il suo collegamento |
| `professionista` | Non si decide al posto di chi conosce il caso |

Si accendono e si spengono anche dal cruscotto. Il servizio di ascolto di
`difficolta` si indica con
`{"nome": "difficolta", "rimanda": {"titolo": "…", "url": "https://…"}}`.
Una regola del pack con lo stesso nome prende il posto di quella comune.

**Le regole del pack.** In `pack.json`, sotto `guardrail.regole`, ogni regola ha:

- `nome` e `regola`, il testo. La regola dice da sé a quale caso si applica,
  e quando quel caso non c'è si risponde normalmente;
- `rimanda`: la pagina a cui la risposta manda. Il suo indirizzo è sempre
  citabile;
- `in_coda`: se la regola si ripete in fondo al contesto. Serve per le regole
  che devono scattare, come un'emergenza;
- `casi`: domande con le frasi che la risposta **deve** e **non deve**
  contenere. Almeno un caso per regola, e almeno un caso in cui la regola
  **non** deve scattare.

Nei `non_deve` vanno messe frasi, non parole sole. Una parola sola dà falsi
allarmi: su perlconsulting «preventivo» compariva in «un lavoro preventivo
sulle competenze», in una risposta giusta.

## 6. Gli strumenti

Uno strumento è un server MCP che il pack dichiara in `mcp_servers.json`:

- `name`, `transport` (`sse`, `streamable_http`, `stdio`), `url` o `command`;
- `headers` con `${VARIABILE}`: il segreto sta nel `.env`, non nel file;
- `chi_risponde`: come il motore nomina il server parlando al modello (per
  esempio «il registro delle sperimentazioni»).

Per ogni strumento, una scheda sotto `tools`:

- `quando`: le situazioni in cui la risposta sta nello strumento e non nelle
  pagine. **È ciò che il modello legge per scegliere**: prima di cercare
  nella wiki, una chiamata breve gli chiede quale strumento serve, con queste
  righe davanti. Se ne sceglie uno, la risposta viene solo da lui e le pagine
  non si cercano;
- `dopo_il_risultato`: cosa fare del risultato;
- `etichetta`: la riga che si legge nel widget durante l'attesa;
- `argomenti_fissi`: con cosa si chiama. Il motore non passa argomenti
  ricavati dalla conversazione: la selezione la fa la riduzione, sulla
  domanda;
- `riduzione`: come si accorcia un risultato grande prima di darlo al
  modello (vedi le schede di `pack-gbm`);
- `negato`: uno strumento che c'è ma non si usa, con il perché scritto.

Senza strumenti: `{"servers": []}`. La scelta non si fa e ogni risposta viene
dalla wiki.

Un'email a chi gestisce il chatbot è uno strumento della piattaforma, con
`"tipo": "email"`: la manda il motore, dopo che la persona ha controllato e
confermato un modulo. Server, schede ed email si configurano anche dalla
pagina **Strumenti** del cruscotto. Tutto in `docs/strumenti.md`.

## 7. La misura

Prima di mettere il pack davanti a qualcuno, il banco. Le domande stanno in
`casi.md`, una per riga:

```
- id | domanda | strumento atteso | pagine attese | frasi attese | nota
```

Domande vere, scritte come le scriverebbe chi usa il chatbot: anche mal
formulate, con il soggetto sottinteso. Alcune fuori tema, per vedere che
l'assistente dice di non sapere invece di prendere la risposta altrove. I
casi dei guardrail stanno in `pack.json`, accanto alle regole.

```bash
.venv/bin/python -m backend.app.agent casi
.venv/bin/python -m backend.app.agent misura --giri 1 --out ../pack-<nome>/misure/<modello>.md
```

Il rapporto dice, per ogni caso, cosa ha scelto il modello, quali pagine ha
ricevuto, la risposta e il verdetto sulle soglie. Un caso che fallisce si
legge prima di correggere: può essere sbagliata la risposta, la regola, o il
caso stesso. `--solo <id> ...` ripete solo quei casi.

Il banco su un modello di sviluppo non vale per la produzione: prima della
produzione si rifà sul modello che servirà davvero.

## 8. Provarlo

```bash
npm run build --prefix widget
PACK_DIR=../pack-<nome> .venv/bin/python -m uvicorn backend.app.main:app --port 8000 --no-access-log
```

Si apre la pagina di prova del cruscotto, http://localhost:8000/admin/widget/sito
(«Pagina di prova» nel menu), e si fanno le domande di `casi.md` a mano:
saluto e avvertenza sono quelli del pack, le citazioni si aprono, una domanda
fuori tema riceve un «non lo so», e «Informazioni e privacy» mostra i testi
del pack e dove girano i modelli. Prima di pubblicare, il controllo del pack
non deve avere righe «prima di pubblicare». `/health` dice quale pack e quale modello
stanno rispondendo.

Il server di sviluppo del widget (`npm run dev --prefix widget`, porta 5173)
serve solo a chi modifica il codice del widget.

## Il vocabolario

`pack.json` elenca in `vocabolario` le parole del dominio. Il controllo di
forma le cerca nelle stringhe del motore: se ne trova una, il dominio è
entrato nel codice, e va riportato nel pack. È la prova che il motore resta
di tutti.
