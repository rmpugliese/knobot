# Il widget in un sito WordPress

Il widget è un file JavaScript solo, `knobot.js`, che si aggiunge alla pagina
con un tag `<script>`. Non serve un plugin dedicato né codice WordPress da
mantenere.

## Cosa serve prima

1. **Il backend raggiungibile in https**, per esempio
   `https://chat.esempio.it`. Lo si verifica aprendo
   `https://chat.esempio.it/health`.
2. **Il widget compilato.** Lo si costruisce con:

   ```bash
   npm run build --prefix widget
   ```

   Il backend serve il file che ne esce, `widget/dist/knobot.js`, a
   `/widget/knobot.js`: lo si verifica aprendo
   `https://chat.esempio.it/widget/knobot.js`. Non serve pubblicarlo altrove.
3. **Un'installazione per il sito** in `installations.json` del backend, con
   il suo token e l'origine del sito, scritta esattamente come la vede il
   browser (protocollo e dominio, senza barra finale):

   ```json
   {
     "token": "un-token-lungo-e-casuale",
     "name": "Sito di produzione",
     "origins": ["https://www.esempio.it"],
     "rate_limit_per_minute": 60,
     "enabled": true
   }
   ```

   Il token sta nella pagina, quindi chiunque lo vede: non è un segreto. Il
   backend accetta le richieste con quel token solo da quell'origine.
   Dopo una modifica a `installations.json` il backend va riavviato.

## Lo snippet

Il cruscotto lo scrive già, con il token dell'installazione, nella pagina
**Widget**. Qui sotto c'è la forma, con gli attributi che si possono
aggiungere.

```html
<script
  src="https://chat.esempio.it/widget/knobot.js"
  data-api-url="https://chat.esempio.it"
  data-token="un-token-lungo-e-casuale"
  defer
></script>
```

Nome dell'assistente, sottotitolo, testo del pulsante e colori vengono dal
pack. Per cambiarli su questo sito soltanto si aggiunge un attributo:

| Attributo | Cosa cambia |
|---|---|
| `data-title` | Il nome nell'intestazione del pannello |
| `data-subtitle` | La riga sotto il nome |
| `data-launcher` | Il testo del pulsante che apre |
| `data-shape` | La forma del pulsante: `testo`, `icona` o `icona_e_testo` |
| `data-color` | Il colore del pulsante, dell'intestazione e delle bolle di chi scrive, `#rrggbb` |
| `data-color-text` | Il colore del testo sopra `data-color` |
| `data-greeting` | Il saluto, al posto di quello del pack |
| `data-container` | Dove disegnare la chat dentro la pagina, come selettore CSS (`#assistente`): niente pulsante, la chat riempie quell'elemento ed è sempre aperta |

Se si cambia `data-color`, va scelto anche `data-color-text` con un
contrasto di almeno 4,5:1: il controllo del pack verifica i colori del pack,
non quelli scritti nella pagina.

### La chat dentro una pagina

Per una pagina dedicata all'assistente, invece del pulsante in basso a
destra: un elemento con un'altezza, e lo script che lo nomina.

```html
<div id="assistente" style="height: 70vh"></div>
<script
  src="https://chatbot.example.org/widget/knobot.js"
  data-api-url="https://chatbot.example.org"
  data-token="knobot_esempio_..."
  data-container="#assistente"
  defer
></script>
```

L'elemento deve esserci quando lo script parte: con `defer` basta che sia
nella pagina. Se non c'è, il widget torna al pulsante in basso a destra. In
un'applicazione che disegna le pagine da sé (React, Vue), si chiama
`Knobot.init({ apiUrl, token, container: "#assistente" })` dopo che
l'elemento è comparso.

## Dove incollarlo

**Con un plugin per gli snippet** (WPCode, «Insert Headers and Footers» o
simili): nuovo snippet di tipo HTML, posizione «Footer», su tutto il sito
oppure solo sulle pagine scelte. È il modo consigliato: sopravvive agli
aggiornamenti del tema.

**Nel tema**: nel `footer.php` di un tema figlio, prima di `</body>`. Mai nel
tema principale, che un aggiornamento sovrascrive.

## Cosa controllare

- **Plugin di ottimizzazione e cache** (Autoptimize, WP Rocket, LiteSpeed
  Cache, SG Optimizer…). Se uniscono, rinviano o spostano gli script, il
  widget non trova i suoi attributi `data-*`. Lo script va escluso
  dall'ottimizzazione JavaScript (di solito c'è un campo «escludi» in cui si
  scrive `knobot.js`). Dopo ogni modifica si svuota la cache.
- **Content Security Policy.** Se il sito ne ha una, servono
  `script-src https://chat.esempio.it` e
  `connect-src https://chat.esempio.it`.
- **I margini del telefono.** Perché il widget rispetti notch e barra di
  sistema, il tema deve avere `viewport-fit=cover` nel suo
  `<meta name="viewport">`. Senza, funziona lo stesso con un margine fisso.
- **Un limite.** Se il tema mette un `transform` o un `filter` su `<html>` o
  su `<body>`, nessun elemento fisso resta fisso, il widget compreso: il
  pannello scorre con la pagina. Succede con alcuni temi che animano
  l'apertura dei menu. La cura sta nel tema, non nel widget.
- **Durante l'affiancamento con un altro chatbot** (Voiceflow), i due widget
  non stanno sulla stessa pagina: si sovrapporrebbero nello stesso angolo.

## Se non compare

| Cosa si vede | Cosa controllare |
|---|---|
| Niente, nessun pulsante | Lo script è nella pagina? (sorgente della pagina, cerca `knobot.js`). Un plugin di ottimizzazione l'ha spostato? |
| Il pulsante c'è, ma il saluto è quello generico | Il backend non risponde a `/benvenuto`: indirizzo sbagliato in `data-api-url`, oppure l'origine non è in `installations.json` |
| «origin_not_allowed» nella console del browser | L'origine del sito non è fra quelle dell'installazione. Va scritta con `https://` e con o senza `www` come la usa davvero il sito |
| «token_unknown» | Il token nello snippet non è quello di `installations.json`, o il backend non è stato riavviato |
