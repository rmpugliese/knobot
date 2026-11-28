# Gli strumenti

Uno strumento è ciò che il chatbot può fare oltre a leggere la wiki:
interrogare un registro attraverso un server MCP, o mandare un'email a chi
gestisce il chatbot. Li dichiara il pack, in `mcp_servers.json`, e li sceglie
il modello a ogni turno, leggendo la scheda di ciascuno.

Si configurano dalla pagina **Strumenti** del cruscotto
(`http://localhost:8000/admin/strumenti`), oppure a mano nel file. In tutti e
due i casi:
- il file si riscrive solo se il pack passa il controllo (`pack.forma`);
- il cambio vale dal turno dopo, senza riavviare;
- i segreti stanno nel `.env`, e il file ne riceve solo il nome, `${NOME}`.

Il file sta nel repository del pack: dopo un cambio dal cruscotto lo si
committa lì.

## Un server MCP

Nella pagina, «Un server nuovo» chiede:

| Campo | Cosa mettere |
|---|---|
| Nome | Corto, senza spazi. Il modello vede gli strumenti come `<nome>__<strumento>` |
| Trasporto | `sse` o `streamable_http` |
| Indirizzo | L'indirizzo http(s) del server |
| Intestazioni | Per esempio `Authorization` con `Bearer …` |

Il valore di un'intestazione scritto in chiaro va nel `.env`, con un nome
derivato dal server e dall'intestazione (`<SERVER>_<INTESTAZIONE>`). Nel file
resta `${NOME}`. La pagina non lo rilegge: un campo lasciato vuoto tiene il
valore già salvato.

**Prova il collegamento** elenca gli strumenti che il server offre, prima di
salvare. Un server che non risponde resta spento con il suo errore, come
all'avvio, e il chatbot risponde dalla sola wiki.

I server `stdio` si dichiarano solo a mano nel file: lanciano un comando
sulla macchina, e il cruscotto non lo fa scrivere a nessuno.

### Le schede

Ogni strumento di un server ha una scheda. Il pack la aggiunge a ciò che lo
strumento dice di sé:

- **etichetta**: la riga che il widget mostra mentre aspetta («Cerco gli
  studi aperti»);
- **quando**: le situazioni in cui la risposta sta lì e non nelle pagine. Il
  modello le legge prima di scegliere;
- **dopo il risultato**: cosa fare di ciò che lo strumento restituisce;
- **negato**: lo strumento non si usa, e la ragione. Uno strumento nuovo che
  un server comincia a offrire, senza scheda, il modello lo vede senza sapere
  quando chiamarlo: si nega finché non ha la sua scheda.

`quando` e `dopo il risultato` si vedono anche nella pagina dei prompt, che
legge lo stesso file.

Uno strumento con una scheda nuova si misura con il banco: un caso in
`casi.md` del pack per ciascuna situazione del `quando`, e uno in cui non va
chiamato (`docs/nuovo-pack.md`, «La misura»).

## L'email

L'email è uno strumento della piattaforma: nessun server MCP, la manda il
motore via SMTP. Nel file è una voce con `"tipo": "email"`, e il modello la
vede come `<nome>__scrivi`.

Il modello non manda niente. Quando la sceglie:
1. una chiamata breve precompila l'oggetto e il messaggio dalla
   conversazione;
2. il widget mostra un modulo, e la persona corregge, completa e conferma;
3. il codice controlla i campi e solo allora manda.

Parte esattamente ciò che la persona ha visto. Il destinatario lo scrive il
pack, mai il modello, e l'email ha come `Reply-To` l'indirizzo di chi ha
scritto: per rispondergli basta «Rispondi».

Nel registro delle conversazioni resta solo che un'email è stata proposta,
mandata o non mandata: mai nome, indirizzo o testo.

### Configurarla

Nella pagina Strumenti, scheda dell'email:

| Campo | Cosa fa |
|---|---|
| Destinatario | A chi arrivano i messaggi |
| Prefisso dell'oggetto | Per riconoscerli nella casella, per esempio `[gliobot]` |
| Informativa | Il testo accanto al consenso: chi legge i dati e a cosa servono |
| Quando | Le situazioni in cui il modello propone il modulo |
| Campi in più | Uno per riga, con le frecce per l'ordine |

I campi che ci sono sempre sono nome, email, oggetto, messaggio e consenso.
Un campo in più ha un tipo (testo, testo lungo, email, telefono, scelta,
casella), può essere obbligatorio, e può essere proposto dal modello.

Il chatbot non propone il modulo di sua iniziativa: compare solo quando la
richiesta lo chiede. E la regola `pericolo` viene prima: a chi sta male si
dice di chiamare i soccorsi, non di aspettare una risposta via email. Il
`quando` dell'email si misura come quello di ogni strumento, con un caso che
la propone, uno di pericolo e uno di informazione.

Un pack senza email ha in fondo alla pagina il modulo per crearla.

### La posta

Le impostazioni SMTP valgono per tutte le email del processo, e stanno nel
`.env`. Si cambiano nella sezione «La posta» della pagina Strumenti:

| Variabile | Cosa |
|---|---|
| `SMTP_HOST` | Il server, oppure `cartella` |
| `SMTP_PORT` | 465 per SSL, 587 (o altro) per STARTTLS |
| `SMTP_UTENTE` | L'utente della casella, di solito l'indirizzo intero |
| `SMTP_PASSWORD` | Si scrive e non si rilegge: la pagina dice solo se c'è |
| `SMTP_MITTENTE` | L'indirizzo che compare come mittente |

**In sviluppo**, `SMTP_HOST=cartella`: non parte niente, e ogni email si
scrive come file `.eml` in `logs/<pack>/posta/`. Si apre con un programma di
posta, o si legge come testo.

**Con un server vero**, per esempio una casella Aruba: server
`smtps.aruba.it`, porta 465, utente e mittente l'indirizzo della casella, e
la password scritta nella pagina. Il server della posta decide da solo dove
va l'email: con `cartella` resta un file anche se la password c'è.

**Manda una prova**, nella scheda dell'email, spedisce un messaggio di prova
al destinatario (o lo scrive nella cartella) e mostra l'esito. Se il server
rifiuta, l'errore dice se è la password, il server o la porta.

## Provare dal widget

Il backend serve anche il widget, e il cruscotto ha due pagine per provarlo,
sulla stessa porta del backend:
- **Widget** (`/admin/widget`): la bolla attiva e il codice da incollare in
  un sito;
- **Pagina di prova** (`/admin/widget/sito`): una pagina finta di sito con il
  widget sopra.

Le domande fatte lì sono conversazioni vere, e l'email, se la si manda,
parte davvero, a meno che il server della posta non sia `cartella`.
