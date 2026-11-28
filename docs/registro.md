# Il registro delle conversazioni

Serve a capire dove la conoscenza manca, non a sapere chi ha scritto.

## Dove sta

`logs/<pack>/AAAA-MM-GG.jsonl` nella radice di knobot, un file per giorno
(UTC) e per pack. La cartella si cambia con `LOG_DIR` nel `.env`. `logs/` non
entra mai nel repository: contiene testo che può essere sanitario. File e
cartella sono leggibili solo dall'utente del servizio.

## Cosa contiene

Una riga JSON per turno, e una per ogni pollice:

```json
{"tipo": "turno", "quando": "2026-11-22T09:14:03Z", "sessione": "…", "turno": "…",
 "installazione": "…", "pack": "pack-gbm", "modello": "balanced", "lingua": "it",
 "domanda": "…", "risposta": "…", "esito": "risposta", "scelta": "nessuno",
 "strumenti": [], "pagine": ["diagnosi"], "rimedi": 0, "motivi": [],
 "tempi": {"scelta": 3.6, "wiki": 0.2, "risposta": 41.6, "verifica": 0.0}}
{"tipo": "feedback", "quando": "…", "turno": "…", "valore": "giu"}
{"tipo": "quota", "quando": "…", "installazione": "…"}
```

- I giudizi della valutazione (Fase 10c) stanno in `valutazioni.jsonl`,
  nella stessa cartella: una riga per giudizio, con `turno`, `sessione`,
  `chi` (`modello` o `persona`), i tre `punti`, i `motivi`, `manca` e una
  `nota`. Per ogni turno vale l'ultima riga. Durano quanto il registro.
- Le cancellazioni per le richieste degli interessati (Fase 10c) riscrivono
  i file dei giorni senza le sessioni scelte, e lasciano una riga in
  `cancellazioni.jsonl`: data, quante sessioni e turni, motivo. Nessun
  testo, nessun codice di sessione.
- `quota` (dalla Fase 10c): un'installazione ha superato la sua quota e
  una richiesta è stata respinta. Nessun testo; una riga al minuto per
  installazione, anche se le richieste respinte sono cento.

- `esito`: `risposta`, `ripiego` (la verifica ha scartato la risposta due
  volte) oppure `errore`.
- `citazioni`: quante fonti diverse cita la risposta.
- `sessione` ricuce i turni di una conversazione: nasce nel browser e muore
  con la scheda.
- Il pollice si lega al turno con `turno`.

## Cosa non contiene

- **Email, telefoni, codici fiscali**: sostituiti da `[email]`,
  `[telefono]`, `[codice fiscale]` prima della scrittura.
- **Indirizzi IP**, né qui né nel log del server: il backend si avvia con
  `--no-access-log`.
- **Cookie o identificativi persistenti.**
- **I nomi di persona non sono tolti.** Riconoscerli non è deterministico:
  se ne riparla con il modello di produzione.

## Quanto resta

90 giorni, o quanti ne dice `LOG_GIORNI` nel `.env`. I file più vecchi si
cancellano all'avvio e al primo turno di ogni giorno nuovo.

## Come si legge

```bash
# i turni di oggi
jq -c 'select(.tipo=="turno") | {quando, domanda, esito}' logs/pack-gbm/$(date -u +%F).jsonl
```

```bash
# i ripieghi degli ultimi giorni
cat logs/pack-gbm/*.jsonl | jq -c 'select(.esito=="ripiego") | {quando, domanda}'
```

```bash
# i pollici giù, con il loro turno
cat logs/pack-gbm/*.jsonl | jq -c 'select(.tipo=="feedback" and .valore=="giu")'
```

```bash
# dove va il tempo della scrittura, turno per turno
jq -r 'select(.tipo=="turno") | .tempi.risposta' logs/pack-gbm/*.jsonl
```

Le domande rimaste senza risposta le raccoglie anche il lint della wiki
(`python -m backend.app.wiki lint`), raggruppate e contate: quelle finite nel
ripiego e quelle senza nessuna pagina.

## Come si cancella

Un giorno intero: si cancella il suo file. Una conversazione sola, per una
richiesta di chi l'ha scritta, si cerca, si esporta e si cancella dal
cruscotto, nella pagina «Richieste degli interessati»
([cruscotto.md](cruscotto.md)): la cancellazione toglie le righe della sua
`sessione`, i pollici e i moduli dei suoi turni, e i loro giudizi.
