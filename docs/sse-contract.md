# Contratto degli eventi SSE

Versione **1**. Riportata in ogni evento `meta` come campo `v`.

`POST /chat` risponde `text/event-stream`. Ogni evento è una riga
`data: <json>` seguita da una riga vuota.

## Richiesta

```http
POST /chat
Content-Type: application/json
X-Installation-Token: <token dell'installazione>

{
  "messages": [{"role": "user", "content": "Che ore sono?"}],
  "session_id": "a1b2c3"
}
```

`session_id` è facoltativo: se manca lo genera il server e lo restituisce in
`meta`. Il client lo conserva per la durata della scheda e lo rimanda nei turni
successivi.

`messages` contiene lo storico della conversazione, l'ultimo messaggio è quello
nuovo. Ruoli ammessi: `user` e `assistant`. Il messaggio di sistema lo mette il
backend e non è negoziabile dal client.

> Il widget non può usare `EventSource`: fa solo GET e non permette di
> impostare intestazioni, quindi non potrebbe mandare né i messaggi né il
> token. Si usa `fetch` con lettura incrementale del corpo.

## Eventi

| Evento | Campi | Quando |
|---|---|---|
| `meta` | `v`, `session_id`, `turn_id` | Primo evento, sempre |
| `token` | `text` | Frammento di risposta, da concatenare |
| `tool_start` | `tool`, `label` | Comincia un passo del turno: uno strumento, o una fase come `lingua`, `scelta`, `wiki`, `risposta`, `verifica`, `rimedio` |
| `tool_end` | `tool`, `ok` | Quel passo è finito |
| `attesa` | `secondi` | Il servizio del modello è occupato o non si raggiunge, e il backend riprova fra `secondi`. Il widget lo dice sul passo in corso. Vedi «Quando il modello è occupato» |
| `modulo` | `azione`, `token`, `campi`, `valori`, `informativa`, `testo` | Il modello ha scelto uno strumento della piattaforma che agisce fuori, come l'email: il widget mostra un modulo da confermare. Vedi «Il modulo di un'azione» |
| `error` | `code`, `message` | Fallimento; `message` è mostrabile all'utente |
| `done` | — | Ultimo evento di un turno riuscito |

### Regole

1. **`meta` arriva sempre per primo**, anche se subito dopo arriva un errore.
2. **Un turno finisce con `done` oppure con `error`**, mai entrambi, mai
   nessuno dei due. È ciò che permette all'interfaccia di sapere quando
   smettere di attendere.
3. **I tipi sconosciuti si ignorano.** Un widget installato su un sito può
   restare indietro rispetto al backend: aggiungere un evento non deve
   romperlo. Per questo aggiungerne uno non incrementa `v`.
4. **`label` è già pronta per l'utente.** Il client la mostra com'è: non
   traduce né interpreta i nomi degli strumenti.
5. **I `token` arrivano solo quando la risposta è verificata.** Il backend
   accumula il testo del modello, controlla che citi pagine davvero lette, e
   solo allora lo manda. Durante l'attesa il client ha `tool_start` e
   `tool_end` per dire a chi guarda che qualcosa sta succedendo. Il primo
   disegno faceva scorrere il testo mentre arrivava e lo cancellava se non
   reggeva: chi leggeva vedeva comparire una risposta e poi sparire, che è
   peggio di aspettare.

### Codici di errore

| Codice | Significato |
|---|---|
| `llm_unavailable` | Il servizio del modello non risponde, nemmeno dopo i tentativi |
| `llm_timeout` | Il modello non ha risposto entro il tempo massimo |
| `llm_protocol` | Risposta del modello non valida o di errore |
| `max_iterations` | Troppi passaggi di strumenti in un solo turno |
| `internal` | Guasto non previsto del servizio |

### Quando il modello è occupato

Se il servizio del modello risponde 429 («troppe richieste») o un 5xx, o non
si raggiunge, **prima che il modello abbia scritto qualcosa**, il backend
riprova:
- aspetta quanto chiede `Retry-After`, o altrimenti 1, 2, 4 secondi;
- il chatbot fino a 2 volte, entro 10 secondi di attesa per chiamata;
- se l'attesa sforerebbe il tetto, rinuncia subito, e arriva l'`error` di
  sempre.

Prima di ogni attesa arriva `attesa`. Non dice lo stato del servizio: a chi
aspetta basta sapere che si riprova. Una risposta già cominciata non si rifà,
e un errore dopo la prima parola resta un errore.

```
data: {"type":"tool_start","tool":"risposta","label":"Scrivo la risposta"}
data: {"type":"attesa","secondi":1.0}
data: {"type":"tool_end","tool":"risposta","ok":true}
data: {"type":"token","text":"Ecco..."}
```

## Esempio: turno con uno strumento

```
data: {"type":"meta","v":1,"session_id":"a1b2c3","turn_id":"9f8e7d"}

data: {"type":"tool_start","tool":"ora_corrente","label":"Controllo l'ora"}

data: {"type":"tool_end","tool":"ora_corrente","ok":true}

data: {"type":"token","text":"Sono"}

data: {"type":"token","text":" le 18:42"}

data: {"type":"token","text":" del 13 settembre."}

data: {"type":"done"}
```

## Esempio: errore a metà risposta

Il modello ha già scritto qualcosa e poi la connessione cade. Il client tiene
il testo ricevuto e mostra l'errore sotto; l'attesa termina comunque.

```
data: {"type":"meta","v":1,"session_id":"a1b2c3","turn_id":"1c2d3e"}

data: {"type":"token","text":"Gli studi clinici"}

data: {"type":"error","code":"llm_unavailable","message":"Nessuna risposta da http://localhost:1234/v1. Il servizio del modello e' avviato?"}
```

Non segue nessun `done`: l'errore **è** la chiusura del turno.

## Errori prima dell'inizio del turno

Token e origine si verificano **prima** che il turno cominci, quindi non
producono un evento SSE: rispondono con un codice HTTP e un corpo JSON che usa
lo stesso vocabolario del contratto.

```json
{ "detail": { "code": "token_unknown", "message": "Token non riconosciuto." } }
```

| HTTP | Codice | Significato |
|---|---|---|
| 401 | `token_missing` | Intestazione `X-Installation-Token` assente |
| 401 | `token_unknown` | Token non presente fra le installazioni |
| 401 | `token_disabled` | Installazione revocata |
| 403 | `origin_not_allowed` | L'`Origin` non è fra quelle dichiarate |
| 429 | `rate_limited` | Quota esaurita; la risposta porta `Retry-After` |
| 422 | — | Richiesta non valida (messaggi assenti, troppo lunghi, ruolo non ammesso) |

Un'origine **assente** non viene rifiutata: le richieste che non partono da una
pagina non la mandano. Il vincolo serve a legare il token a un sito, e i
browser l'`Origin` la mandano sempre su una POST cross-origin, che è il caso
di chi copia lo snippet altrove.

## Il modulo di un'azione

Alcuni strumenti fanno qualcosa fuori, come mandare un'email a chi gestisce
il chatbot. Il modello non li esegue: li sceglie, e il turno manda un evento
`modulo` invece di una risposta. Dopo il modulo arrivano una riga di testo
(`token`) e `done`, come in ogni turno.

```
data: {"type":"modulo","azione":"posta__scrivi","token":"eyJz…","campi":[…],"valori":{"oggetto":"…","messaggio":"…"},"informativa":"…","testo":"…"}
```

- **`campi`** è l'elenco dei campi da mostrare, nell'ordine. Ognuno ha:
  - `nome`, `etichetta`, `tipo` (`testo`, `testo_lungo`, `email`,
    `telefono`, `scelta`, `casella`);
  - `obbligatorio`;
  - `opzioni`, per una scelta;
  - `massimo`, in caratteri; 0 vuol dire la misura del tipo.

  L'ultimo campo è sempre `consenso`, accanto al quale va il testo di
  `informativa`.
- **`valori`** contiene ciò che il modello propone, di solito oggetto e
  messaggio. La persona lo può cambiare.
- **`token`** lega la conferma a questa sessione e a questo turno. Vale una
  volta sola e scade dopo 30 minuti, o al riavvio del servizio.

Quando la persona conferma:

```
POST /azione/conferma
X-Installation-Token: …

{"token": "eyJz…", "session_id": "…", "valori": {"nome": "…", "email": "…", "oggetto": "…", "messaggio": "…", "consenso": true}}
```

| HTTP | Corpo | Significato |
|---|---|---|
| 200 | `{"ok": true, "messaggio": "…"}` | Mandato. `messaggio` si mostra al posto del modulo |
| 422 | `{"ok": false, "errori": {"email": "…"}, "messaggio": "…"}` | Un campo non va: l'errore si mostra accanto al campo, e si può riprovare con lo stesso `token` |
| 409 | `{"ok": false, "messaggio": "…"}` | Il `token` non vale più: già usato, scaduto, o di un'altra conversazione |
| 502 | `{"ok": false, "messaggio": "…"}` | Il server di posta non ha accettato: si può riprovare |

La conferma passa dagli stessi controlli di `/chat`: token
dell'installazione, origine e quota.
