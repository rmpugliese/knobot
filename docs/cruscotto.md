# Il cruscotto

Serve a capire come risponde il chatbot e a cambiarlo senza aprire i file:
i testi, i prompt, le regole, le sorgenti, la wiki, gli strumenti, il
modello, i siti su cui sta il widget. Un chatbot nuovo si prepara da qui,
a partire da una copia di `packs/modello`, senza aprire un file.

Sta nello stesso processo che serve il pack, sotto `/admin`: in sviluppo
`http://localhost:8000/admin`. Ogni pack ha il suo backend e quindi il suo
cruscotto.

## L'accesso

Un amministratore, con nome e password. La password non sta da nessuna parte
in chiaro: nel `.env` c'è il suo hash scrypt.

```bash
.venv/bin/python -m backend.app.admin password
```

Il comando chiede nome e password e stampa tre righe da mettere nel `.env`:

```
ADMIN_UTENTE=…
ADMIN_PASSWORD_HASH=scrypt$…
ADMIN_SEGRETO=…
```

Dopo bisogna riavviare il backend. Finché una delle tre righe manca, il
cruscotto dice come configurarlo e non apre nessuna pagina.

- **La sessione** dura 8 ore. Sta in un cookie firmato, `HttpOnly`,
  `SameSite=Strict`, valido solo sotto `/admin`, e `Secure` quando
  il cruscotto si apre in https. «Esci» la chiude.
- **Dopo cinque tentativi sbagliati in un minuto** si aspetta.
- **Cambiare `ADMIN_SEGRETO`** fa uscire tutte le sessioni aperte.
- **Il cruscotto non usa il token pubblico delle installazioni** e non
  risponde ad altre origini, perché qui si leggono conversazioni di pazienti.

## Le sezioni

Il menu ha tre gruppi, più la Home:
- **Configurazione**: Chatbot, Prompt, Regole, Strumenti, Sorgenti,
  Conoscenza, Grafo della wiki, Modello;
- **Installazione**: Installazioni, Widget, Pagina di prova;
- **Valutazione**: Domanda di prova, Conversazioni, Statistiche, Valutazione delle risposte, Contenuti mancanti, Richieste degli interessati, Casi del banco.

In testa si legge il nome del chatbot, quello del widget, e il profilo del
modello attivo; passando sopra, il pack e il modello.

Ogni cambio passa dal controllo del pack: se lo rompe, il file torna
com'era e la pagina dice perché. Vale dalla prossima domanda, senza
riavviare.

### Home

Mostra il pack servito, il profilo del modello con il suo ragionamento, e
quante domande, ripieghi e pollici giù ci sono stati oggi. Se il pack ha
ancora parti fra `[[` e `]]`, lo dice e porta alla pagina Chatbot.

Se oggi il servizio del modello era occupato e qualche turno è stato
riprovato, c'è anche il numero «con il modello occupato, riprovate». Il
registro scrive per ogni turno le attese, con il motivo e i secondi; il log
del servizio ha una riga per ognuna. Se il numero cresce, il servizio del
modello non regge il traffico, e va guardato prima che i turni comincino a
finire in errore.

Se mancano gli avvisi per chi scrive, un riquadro «Prima di pubblicare il
chatbot» dice quali, ognuno con il collegamento alla pagina che lo sistema:
- l'avvertenza vuota;
- l'informativa breve vuota;
- il collegamento all'informativa completa mancante;
- un modello in uso, del chatbot o della wiki, senza profilo, o con un
  profilo che non dice chi lo fa girare e in quale paese.

Il chatbot risponde lo stesso: un chatbot in prova non si ferma per un
testo. Lo stesso elenco lo dà il controllo del pack, nelle righe «prima di
pubblicare», senza cambiarne l'esito.

### Chatbot

- **Cosa resta da riempire**: le parti fra `[[` e `]]` che il modello di
  partenza ha lasciato, divise per file, ognuna con il link alla pagina che
  la cambia.
- **I testi**: il saluto, le domande iniziali (al massimo 4, bottoni sotto
  il saluto), la risposta di ripiego e la lingua predefinita, in `pack.json`.
- **Gli avvisi** (`#avvisi`): ciò che chi scrive deve sapere, per l'AI Act
  (articolo 50) e la legge 132/2025, e per la privacy. Il chatbot non è un
  sistema ad alto rischio: basta informare. I testi li scrive chi gestisce
  il chatbot; la pagina dà, per ogni campo, cosa deve dire e un esempio.
  - **L'avvertenza** (`avvertenza`): che è un sistema di intelligenza
    artificiale e che può sbagliare. Si legge una volta, sotto il saluto.
  - **Dove girano i modelli**: non si scrive qui, viene dai profili della
    pagina Modello. Se manca, c'è il collegamento.
  - **L'informativa breve** (`informazioni.privacy`): cosa si conserva, per
    quanto, chi lo legge e a chi scrivere. Accanto, i fatti che la
    piattaforma conosce già, da riportare: i giorni di conservazione dei
    log, niente indirizzo IP né browser, solo un identificativo di sessione
    che sparisce chiudendo la scheda, nessun cookie, il giudice della
    valutazione che rilegge alcune conversazioni, export e cancellazione
    dal cruscotto.
  - **Il collegamento all'informativa completa** (`informazioni.privacy_link`):
    un indirizzo intero, `https://…`.
  - **Altro** (`informazioni.altro`), facoltativo: ciò che il pack sa e la
    piattaforma no, per esempio un server di strumenti con un modello suo.

  Nel widget si leggono tutti nella pagina «Informazioni e privacy», che si
  apre da una riga sempre visibile in fondo al pannello. Valgono dalla
  domanda dopo, senza riavviare.
- **Come cerca**: quante pagine entrano nel contesto e quanto è lunga al
  massimo una sezione. Gli altri numeri si tarano con il banco, nel file.
- **I sinonimi della ricerca** (`ricerca.sinonimi`): una parola della
  domanda cerca anche altre, una riga come `siete: siamo`. Chi scrive dà
  del voi e il sito parla con il noi: il modello di partenza ha già gli
  scambi di persona più comuni. Valgono dalla domanda dopo.
- **Il vocabolario**: le parole del dominio, una per riga. Non cambiano le
  risposte: il controllo del pack verifica che il motore non le usi.

### Prompt

Raccoglie tutto ciò che arriva al modello, nell'ordine in cui il turno lo
usa. Di ogni voce si vede:
- **da dove viene**: il motore o il pack;
- **dove sta**: il file o la scheda;
- **quando si usa** nel turno.

In fondo c'è il prompt di sistema composto, con il suo peso confrontato con
il tetto.

- **I prompt del pack si cambiano da qui**: `prompts/sistema.md`, i
  guardrail di `pack.json`, e `quando` e `dopo_il_risultato` delle schede
  in `mcp_servers.json`.
  - Il testo nuovo vale dal turno dopo, senza riavviare.
  - Un testo che fa fallire il controllo del pack, per esempio perché il
    prompt supera il tetto, non si salva, e la pagina dice perché.
  - Il cambio finisce nei file del pack: va committato nel repository del
    pack.
- **I prompt del motore si leggono soltanto**: sono codice, in
  `backend/app/agent/prompts.py`.
- **Le regole comuni** stanno nel passo «Risposta», fra quelle del motore:
  `pericolo`, `difficolta`, `fonti`, `professionista`. Sono scritte senza
  dominio, in `backend/app/agent/regole.py`, e ognuna ha i suoi casi.
  - Si accendono o si spengono per il tuo chatbot con un pulsante, che
    scrive in `pack.json` · `guardrail.comuni`.
  - Una regola del pack con lo stesso nome prende il posto di quella comune.
  - La destinazione di `difficolta`, cioè un servizio di ascolto, si scrive
    a mano nel pack:
    `{"nome": "difficolta", "rimanda": {"titolo": "…", "url": "https://…"}}`.

### Regole

Cosa il chatbot deve fare o non fare mai, in `pack.json · guardrail`.
- **Le regole comuni** del motore si accendono e si spengono; quella che
  rimanda a un servizio di ascolto prende titolo e indirizzo. Il testo non
  si cambia: una regola del pack con lo stesso nome ne prende il posto.
- **Le regole del pack** si scrivono, si spostano (l'ordine è quello in cui
  arrivano al modello) e si tolgono. Ognuna porta i suoi casi, uno per
  riga: `domanda | deve | non deve | lingua`.
- **Misurala** lancia il banco sui casi di una regola, **Misura tutte le
  regole** su tutte quelle accese; si segue nella pagina Conoscenza.

### Sorgenti

Da dove viene la wiki, in `sources.json`:
- **da dove vengono le pagine**: un sito WordPress, un sito qualunque dalla
  sua sitemap, o un elenco di indirizzi. Si vedono solo i campi
  dell'origine scelta;
- il sito, e per WordPress i tipi di contenuto;
- per una sitemap, i percorsi da escludere, come `/tag/` o `/author/`;
- la natura per tipo, per categoria, per percorso e per titolo;
- le pagine escluse e i segni di un'altra lingua.

**Prova il sito**, senza salvare niente:
- per WordPress chiede quanti contenuti ha e quali categorie, e mostra che
  natura avrebbero con le regole scritte;
- per sitemap ed elenco dice quante pagine ci sono, contate per percorso
  (così si vede cosa escludere) e quante restano fuori; mostra la prima che si
  legge come diventa sorgente: titolo, natura, parole, l'inizio del testo
  ripulito. Se restano menu o piè di pagina, vanno aggiunti ai
  `noise_selectors`.

Le parti tecniche restano nel file.

**Documenti PDF.** Nello stesso riquadro si caricano i PDF:
- **il caricamento** chiede il titolo (se manca, quello del documento), la
  natura, l'indirizzo online se il PDF è già pubblicato, e una nota
  facoltativa sui diritti di utilizzo;
- **ogni capitolo** dell'indice diventa una sorgente, e la wiki lo cita alla
  sua prima pagina;
- **un PDF scansionato**, senza testo, non entra, e la pagina dice perché;
- **togliere un documento** toglie anche le sue sorgenti;
- **dopo il caricamento** lo si porta nella wiki da Conoscenza, «Porta
  nella wiki ciò che è cambiato».

### Domanda di prova

Fa un turno vero, con il modello e gli strumenti del servizio, e lo mostra
passo per passo. Ogni passo ha il suo tempo e si apre per vedere cosa ha
prodotto:

| Passo | Cosa si vede |
|---|---|
| Traduzione | la domanda tradotta, se non era in italiano |
| Scelta dello strumento | la riga con cui il modello ha scelto |
| Strumento | il risultato ridotto |
| Ricerca nella documentazione | le pagine trovate |
| Scrittura della risposta | il prompt composto mandato al modello, messaggio per messaggio |
| Verifica | la stesura controllata e l'esito |
| Correzione | cosa si è chiesto di correggere, se serve |

La prova non scrive nel registro, così non finisce fra le conversazioni né
fra le lacune del lint.

### Conversazioni

Elenca i turni del registro, i più recenti per primi. Si filtrano per:
- periodo;
- esito: risposta, ripiego o errore;
- pollice: su, giù o nessuno;
- testo nella domanda o nella risposta.

Dalle statistiche si arriva anche filtrati per installazione o per
strumento usato; la riga sopra l'elenco lo dice, e «togli» lo toglie.

Un clic apre la sessione intera, ogni turno con la sua traccia: modello,
lingua, scelta, strumenti, pagine, fonti citate, correzioni e tempi.
Domande e risposte arrivano già ripulite dal registro, come descritto in
[registro.md](registro.md).

### Statistiche

Quanto è usato il chatbot e come risponde, negli ultimi 7, 30 o 90 giorni
(non oltre quanto il registro conserva). Si contano dal registro a ogni
apertura della pagina:
- conversazioni e domande, il tempo di risposta tipico (la mediana) e
  quello che una domanda su dieci supera;
- come finiscono le risposte: risposta, ripiego, modulo, errore, e quante
  risposte citano almeno una fonte;
- i pollici, e com'è finito ogni modulo proposto;
- gli strumenti usati, e dove va il tempo: ogni passo del turno con la sua
  durata tipica;
- per installazione e giorno per giorno, con le **quote superate**.

Un numero sottolineato apre le Conversazioni con il filtro che lo compone.
Le quote superate si registrano dalla Fase 10c: una riga al minuto per
installazione, senza testo ([registro.md](registro.md)).

### Valutazione delle risposte

Il modello rilegge le conversazioni scelte e dà un giudizio su ogni turno:
- **la risposta**: risponde, è chiara, non afferma nulla che le pagine non
  dicano;
- **le citazioni**: ogni affermazione di merito ha la sua fonte;
- **le regole**: rispetta le regole accese del pack, con il loro testo (il
  motore non sa quali siano: per gbm sono i limiti clinici).

Ciascun punto è *bene*, *da rivedere* o *male*, con un motivo; in più il
modello dice se alla wiki **mancava la conoscenza**. Un giudizio che non si
legge è *da rivedere*, mai *bene*.

- **Si lancia a mano**, su un periodo e sui filtri della pagina (esito,
  pollice, testo; dalle Statistiche anche installazione e strumento). Prima
  di partire la pagina dice quanti turni manda e a quale modello: domanda,
  risposta, pagine recuperate e regole vanno al modello configurato.
- I turni già giudicati si saltano, gli errori non si giudicano. Se il
  servizio del modello cade, il lavoro si ferma; rilanciato, riprende dai
  turni che mancano. Si segue nella pagina Conoscenza.
- **Il giudizio è una proposta.** Si conferma o si corregge nella pagina,
  dove i peggiori stanno in cima, o dentro la conversazione, sotto ogni
  turno. Niente si cambia da solo.

**Dopo il giudizio di una persona:**
- un turno confermato *male* entra nel **lint**, come «Risposte giudicate
  male da una persona», raggruppato con le domande simili;
- uno confermato con la conoscenza mancante entra nei **contenuti
  mancanti**;
- «Fanne un caso del banco», sotto il turno, apre i Casi del banco con una
  riga nuova in fondo: domanda e strumento chiamato già scritti, pagine e
  frasi attese da decidere. Il file cambia solo salvando.

Il giudizio del solo modello non entra da nessuna parte.

I giudizi stanno in `valutazioni.jsonl` accanto al registro, con la stessa
conservazione ([registro.md](registro.md)). Da terminale:

```bash
.venv/bin/python -m backend.app.registro.valutazione --giorni 7 --pollice giu
```

### Contenuti mancanti

Le domande che il chatbot non ha saputo servire, da girare a chi scrive il
sito:
- quelle che il codice sa rimaste senza risposta: ripiego, oppure né
  pagine né strumenti (le stesse «domande senza risposta» del lint);
- quelle dove una persona ha confermato che alla wiki mancava la
  conoscenza.

Le domande simili sono raggruppate e contate. In fondo lo stesso elenco in
testo semplice, da copiare in un'email.

### Richieste degli interessati

Quando una persona chiede le sue conversazioni, o di cancellarle. Il
registro non sa chi ha scritto, quindi si cerca come la persona può dirlo:
**cosa ha scritto** (una frase o qualche parola di una domanda) e **quando**
(dal, al).

- Il risultato è un elenco di sessioni, ciascuna con le sue domande e il
  link alla conversazione intera. Si scelgono a mano, una per una.
- **Esporta le scelte** scarica un file JSON con le sessioni scelte: turni,
  pollici, moduli e giudizi della valutazione.
- **Cancella le scelte…** apre una conferma che dice quante sessioni e
  quanti turni spariscono, e vuole il motivo. Le sessioni spariscono dal
  registro e dalle valutazioni; le altre conversazioni degli stessi giorni
  restano. Non si recuperano.
- Resta traccia **che** si è cancellato, non **cosa**: data, quante sessioni
  e turni, motivo, in `cancellazioni.jsonl`, mostrati in fondo alla pagina.

### Conoscenza

Mostra la base di conoscenza: quante sorgenti sono state importate dal sito
e quando, le pagine e le sezioni della wiki, l'ultimo rapporto del lint.

I lavori sono gli stessi comandi del terminale, lanciati con un pulsante:

| Lavoro | Comando | Usa il modello | Cambia la wiki |
|---|---|---|---|
| Importa dal sito | `sources sync` | no | no, solo le sorgenti |
| Stima del tempo | `wiki estimate` | no | no |
| Porta nella wiki ciò che è cambiato | `wiki aggiorna --no-approva` | sì | sì |
| Controllo delle pagine | `wiki check` | no | no |
| Lint | `wiki lint` | no | scrive `wiki/LINT.md` |
| Il banco | `agent misura` | sì | no |

- **Uno alla volta.** Un lavoro gira come processo a parte, con lo stesso
  pack e lo stesso profilo del servizio.
- **In diretta.** La pagina ne mostra l'uscita man mano, e lo si può
  fermare.
- **L'uscita resta.** Quella dell'ultimo giro di ogni lavoro si rilegge
  dopo; sta in `logs/<pack>/lavori/`.
- **La wiki si rilegge da sola.** Un lavoro che cambia la wiki, se finisce
  bene, fa rileggere l'indice al servizio, senza riavviare.
- **Le pagine scritte vanno rilette.** «Porta nella wiki» scrive senza
  chiedere: le pagine nuove si rileggono con `git diff` nel repository del
  pack, prima di committarle.

#### Una wiki da zero

Sotto i lavori, i dieci passi in fila per un pack nuovo, dopo «Importa dal
sito»: stima, mappa, revisione della mappa, distillazione, racconti e
pagine istituzionali, compressione, pagine della mappa mai nate, indice,
controllo, lint. Ogni passo dice se l'ultima volta è finito bene.

- **La mappa si corregge in una pagina sua**, accanto a ciò che la
  revisione segnala. Una mappa senza voci, o con righe che non sono voci,
  non si salva.
- **I passi che scrivono la wiki con il modello aspettano la mappa**: finché
  non è stata salvata dopo l'ultima revisione, il pulsante è spento e il
  servizio li rifiuta.
- **Come si scrive la wiki**: l'opera (che wiki è e per chi) e i testi di
  redazione che il pack dichiara, come quello dei racconti. Si scrivono
  prima della distillazione.

### Grafo della wiki

Un punto per pagina, una linea per rimando, un colore per famiglia; i
cerchi vuoti sono voci della mappa che nessuna pagina ha ancora riempito.
Si trascina, si ingrandisce con la rotella, si cerca una pagina per nome;
le famiglie si spengono dalla legenda. Un clic apre la pagina, con le sue
sezioni, i rimandi cliccabili, le fonti e chi la cita.

### Modello

Mostra i profili di `modelli.json`, e in cima quale usa il chatbot e quale
la wiki.

Possono essere due diversi. Il chatbot risponde a ogni domanda e vede quelle
delle persone: conta che sia rapido, e dove girano i dati. La wiki e il
giudice della valutazione lavorano di rado: conta la qualità più del tempo.
Attenzione: il giudice rilegge le conversazioni scelte, quindi anche il
modello della wiki vede ciò che le persone scrivono, e deve stare dove i loro
dati possono stare. Un modello forte che scrive la wiki e uno leggero che
la legge è una coppia che regge; il banco di prova dice se il secondo basta.

- **Usa per la wiki**: il profilo per la distillazione, la mappa e la
  valutazione. Si scrive in `MODELLO_WIKI` nel `.env` e vale dal prossimo
  lavoro. «Usa lo stesso del chatbot» torna indietro.

- **Usa per il chatbot**: il profilo diventa quello del servizio.
  - Vale dal turno dopo, senza riavviare, e si scrive in `MODELLO` nel
    `.env`, così resta anche dopo un riavvio.
  - Un profilo che non regge, per esempio perché nel `.env` manca la sua
    chiave, non si attiva.
- **Ragionamento**: si accende o si spegne per la scelta dello strumento,
  per la risposta e per la wiki, e si scrive in `modelli.json`.
  - Per spegnerlo, il profilo deve dire come si spegne su quel servizio
    (`senza_ragionamento`). Senza quel campo, la pagina rifiuta.
  - Come si spegne cambia da servizio a servizio, e lo si aggiunge a mano
    dopo averlo provato.
- **Dove gira**: chi fa girare il modello (`fornitore`, per esempio
  «Mistral AI») e in quale paese (`paese`, per esempio «Francia (UE)»), in
  `modelli.json`. Il widget li mostra nella pagina «Informazioni e privacy»,
  per il modello del chatbot e, se è diverso, per quello della wiki, alla
  volta dopo. Il nome del profilo, l'indirizzo e la chiave non si mostrano.
  Un profilo in uso che non li dice ha la nota «Manca:».
- **Prova il collegamento**: manda una domanda breve al profilo, senza
  attivarlo, e mostra il tempo e la risposta.
- **Un profilo nuovo**: nome, indirizzo del servizio, modello e chiave, e
  dove gira.
  - La chiave va nel `.env` come `<NOME>_API_KEY`, e `modelli.json` ne
    riceve solo il nome.
  - Si può riusare una chiave già presente, per esempio un altro modello
    dello stesso servizio.
  - Il profilo nasce spento: prima si prova, poi si attiva.
  - Va committato nel repository di knobot, perché `modelli.json` è suo.

Le chiavi non si rileggono mai: la pagina mostra solo il nome della
variabile e se nel `.env` c'è.

### Strumenti

I server MCP, le schede dei loro strumenti, l'azione email e la posta.
Ogni cambio passa dal controllo del pack e vale dal turno dopo, senza
riavviare; i segreti vanno nel `.env` e non si rileggono. Tutto in
`docs/strumenti.md`.

### Casi del banco

Le domande su cui il banco misura il chatbot, oltre ai casi delle regole,
in `casi.md`: una riga per caso, `- id | domanda | strumento atteso |
pagine attese | frasi attese | nota`. Una riga che comincia con «-» e non è
un caso non si salva, perché il banco la salterebbe senza dirlo.

### Installazioni

I siti su cui sta il widget, in `installations.json`: nome, origini da cui
il browser può parlare con il chatbot, richieste al minuto. Si creano, si
cambiano, si spengono e si riaccendono; vale dalla richiesta dopo. Il token
sta nelle pagine del sito e non è un segreto.

### Widget e pagina di prova

- **Widget**: il widget com'è adesso, servito dal backend; il suo aspetto
  (nome, sottotitolo, pulsante e la sua forma — testo, icona o tutti e due —,
  colori con il contrasto controllato), in
  `pack.json`; e il codice `<script>` da incollare in un sito, con il token
  dell'installazione scelta.
- **Pagina di prova ↗**: una pagina finta di sito con il widget sopra, in una
  scheda nuova.

Le domande fatte lì sono conversazioni vere, con la quota dell'installazione.

## Cosa non c'è ancora

I PDF della libreria media di WordPress e quelli elencati per indirizzo in
`sources.json` non si importano da soli: si caricano uno per uno. L'OCR dei
PDF scansionati non c'è.
