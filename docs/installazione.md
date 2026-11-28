# Installare knobot su un VPS

knobot gira in un contenitore Docker, uno per chatbot, con la stessa
immagine. Sul server non si preparano file a mano:
- il contenitore parte con una cartella dati vuota;
- la configurazione si fa dal browser, al primo avvio;
- il motore salva da solo `.env`, installazioni, profili e pack.

Davanti c'è **Nginx Proxy Manager**, che dà il certificato HTTPS e porta le
richieste al contenitore. Il contenitore non apre porte sul VPS: lo raggiunge
solo il proxy.

Qui l'esempio è perlconsulting, con l'indirizzo `chat.perlconsulting.it`. Per
un altro chatbot si cambiano il nome e l'indirizzo.

## Cosa serve prima

1. **Un VPS Linux con Docker e il plugin compose.** Si verifica con:

   ```bash
   docker compose version
   ```

2. **Nginx Proxy Manager già acceso**, in Docker, sullo stesso VPS.
3. **Un nome per il chatbot**, per esempio `chat.perlconsulting.it`, con un
   record DNS `A` che punta all'indirizzo del VPS.
4. **Un po' di spazio.** L'immagine pesa qualche centinaio di MB. Ogni
   chatbot tiene nella sua cartella il pack e le conversazioni: pochi MB al
   mese.
5. **Sul Mac**, la cartella di knobot e quella del pack, con la wiki già
   distillata.

## 1. Sul Mac: i due archivi

Dalla cartella di knobot.

Il codice, alla versione committata:

```bash
git archive --format=tar.gz -o knobot.tar.gz HEAD
```

Il pack, con la wiki, le sorgenti e i file di stato. Il comando controlla
prima che il pack sia in forma:

```bash
.venv/bin/python -m backend.app.pack archivio ../pack-perlconsulting
```

Ne escono `knobot.tar.gz` e `pack-perlconsulting.zip`. Il primo va sul
server; il secondo si carica dal browser, al passo 5.

```bash
scp knobot.tar.gz utente@vps:~/
```

## 2. Sul VPS: il codice e la cartella dati

```bash
mkdir -p ~/knobot && tar -xzf ~/knobot.tar.gz -C ~/knobot
```

```bash
cd ~/knobot/deploy
```

La cartella dati del chatbot. Deve essere dell'utente 1000, che è l'utente
del contenitore:

```bash
mkdir perlconsulting && sudo chown 1000:1000 perlconsulting
```

## 3. La rete di Nginx Proxy Manager

Il contenitore si unisce alla rete Docker del proxy. Il suo nome si trova
con:

```bash
docker network ls
```

Di solito ha `npm` o `proxy` nel nome, per esempio `npm_default`. Si scrive
in `deploy/.env`:

```bash
cp .env.example .env && nano .env
```

La riga è `NPM_RETE=npm_default`, con il nome visto sopra. Questo file non
contiene segreti.

## 4. Si accende

```bash
docker compose up -d --build
```

La prima volta costruisce l'immagine, e ci vuole qualche minuto. Poi il
servizio parte senza configurazione e scrive nel log un codice d'accesso:

```bash
docker compose logs knobot-perlconsulting | grep Codice
```

Si vede una riga come:

```
PRIMA CONFIGURAZIONE: apri /admin/prima-configurazione dal browser. Codice d'accesso: a1b2-c3d4-e5f6
```

Il codice cambia a ogni avvio: se il contenitore riparte, si rilegge.

## 5. Nginx Proxy Manager

Nell'interfaccia di Nginx Proxy Manager: **Hosts** → **Proxy Hosts** →
**Add Proxy Host**.

**Scheda Details**

| Campo | Cosa scrivere |
|---|---|
| Domain Names | `chat.perlconsulting.it` |
| Scheme | `http` |
| Forward Hostname / IP | `knobot-perlconsulting` |
| Forward Port | `8000` |
| Cache Assets | spento |
| Block Common Exploits | acceso |
| Websockets Support | spento: non serve |

L'host è il nome del contenitore, non `127.0.0.1`: il proxy gira in un
contenitore suo, e lì `127.0.0.1` è lui stesso.

**Scheda SSL**

| Campo | Cosa scegliere |
|---|---|
| SSL Certificate | Request a new SSL Certificate |
| Force SSL | acceso |
| HTTP/2 Support | acceso |
| HSTS Enabled | acceso, quando tutto funziona |

Il certificato si chiede a Let's Encrypt: il DNS deve già puntare al VPS.

**Scheda Advanced**, nel riquadro «Custom Nginx Configuration»:

```nginx
# Le risposte arrivano a pezzi mentre il modello scrive: niente buffer.
proxy_buffering off;
proxy_cache off;
# Un turno con il modello e gli strumenti può durare più di un minuto.
proxy_read_timeout 300s;
proxy_send_timeout 300s;
# L'archivio del pack e i PDF delle sorgenti si caricano dal cruscotto.
client_max_body_size 100m;
```

Si salva. Per controllare, si apre `https://chat.perlconsulting.it/health`.
Prima della configurazione risponde `{"status": "da configurare", ...}`: il
proxy arriva al contenitore. Se invece risponde «502 Bad Gateway», il proxy
non lo raggiunge: si controlla il nome della rete (passo 3) e il nome del
contenitore (Forward Hostname).

## 6. La prima configurazione, dal browser

Si apre `https://chat.perlconsulting.it/admin`, che porta alla prima
configurazione. Si compila una pagina:

1. **Il codice d'accesso**, quello del log.
2. **Il cruscotto:** il nome e la password per entrare. La password ha
   almeno 12 caratteri, e si salva solo la sua impronta.
3. **Il modello:**
   - uno dei profili;
   - la sua chiave, se ne vuole una.

   Prima di salvare, il motore gli manda una domanda breve. Se non
   risponde, niente si salva.
4. **Il pack:** `pack-perlconsulting.zip`. Si controlla prima di
   installarlo.
5. **Il sito:** `https://www.perlconsulting.it`, l'indirizzo da cui il
   widget sarà incluso.

«Salva e riparti». Se un passo non va, la pagina lo dice e non salva niente.
Quando va, mostra:
- il controllo dell'installazione;
- lo script da mettere nel sito;
- cosa resta da fare.

Poi il servizio riparte da solo.

Dopo qualche secondo, `https://chat.perlconsulting.it/admin` chiede il nome
e la password appena scelti. La prima configurazione non c'è più.

## 7. Il controllo

Sul VPS, quando qualcosa non va, o per essere sicuri:

```bash
docker compose exec knobot-perlconsulting python -m backend.app.installazione controlla
```

Il comando scrive una riga per voce:
- **«ok»** quando c'è;
- **«manca»** quando il chatbot non può rispondere, con cosa fare;
- **«da fare»** per ciò che va sistemato prima di pubblicare, come gli
  avvisi.

Dei segreti dice il nome, mai il valore.

## 8. Il widget nel sito

Lo script l'ha dato la prima configurazione. Il cruscotto lo mostra di nuovo
nella pagina **Widget**. Come metterlo in WordPress: [docs/wordpress.md](wordpress.md).

Prima di pubblicarlo, nella Home del cruscotto si guarda il riquadro «Prima
di pubblicare il chatbot». Sono gli avvisi per chi scrive: privacy, AI Act,
dove girano i modelli.

## Aggiornare

**Il motore.** Sul Mac un archivio nuovo, come al passo 1, copiato con
`scp`. Poi, sul VPS:

```bash
tar -xzf ~/knobot.tar.gz -C ~/knobot
```

```bash
cd ~/knobot/deploy && docker compose up -d --build
```

La cartella dati non si tocca: configurazione, pack e conversazioni restano.

**Il pack.** Dal cruscotto, pagina **Chatbot**, riquadro «Il pack intero»:
- «Importa un pack» carica un archivio nuovo preparato sul Mac;
- il pack di prima resta in `pack-precedente.zip`, nella cartella dati.

L'importazione prende il posto anche delle modifiche fatte dal cruscotto del
server: se servono, prima si scarica il pack con «Scarica il pack com'è
adesso».

## La copia di sicurezza

Tutto ciò che è di un chatbot sta nella sua cartella: configurazione e
segreti, pack, conversazioni. La copia è un archivio di quella cartella:

```bash
cd ~/knobot/deploy && sudo tar -czf ~/perlconsulting-$(date +%F).tar.gz perlconsulting
```

Contiene il `.env` con le chiavi e le conversazioni: va tenuta dove possono
stare.

## Se non risponde

1. **Il contenitore gira?**

   ```bash
   docker compose ps
   ```

2. **Cosa dice il log?**

   ```bash
   docker compose logs --tail 100 knobot-perlconsulting
   ```

3. **Il controllo** (passo 7).
4. **«502 Bad Gateway» dal proxy:** il proxy non raggiunge il contenitore.
   Si controllano la rete (passo 3) e il Forward Hostname (passo 5).
5. **La risposta arriva tutta alla fine, non a pezzi:** manca il blocco della
   scheda Advanced (passo 5).
6. **Il widget non parte sul sito:** l'indirizzo del sito nella pagina
   Installazioni deve essere esattamente quello del browser, con o senza
   `www`.

## Un altro chatbot

In `deploy/compose.yaml` si copia il blocco del servizio, cambiando il nome e
la cartella:

```yaml
  knobot-gliobot:
    <<: *knobot
    container_name: knobot-gliobot
    volumes:
      - ./gliobot:/dati
```

Poi:
- la sua cartella dati, come al passo 2;
- `docker compose up -d`;
- un proxy host suo, come al passo 5, con il suo nome;
- la sua prima configurazione.

Ogni chatbot è un contenitore suo: se uno si blocca, gli altri rispondono.

**Server MCP del pack.** Un server `stdio` dichiarato con un percorso del Mac
non gira nel contenitore. Quelli raggiungibili in rete (`sse`, `http`) sì,
con la loro chiave scritta dalla pagina Strumenti.
