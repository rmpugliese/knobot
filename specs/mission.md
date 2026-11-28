# Mission

Chi riceve una diagnosi di glioblastoma, o se la sente dare per una persona
cara, passa le settimane successive a cercare risposte. Le trova sparse: un
articolo qui, un registro di sperimentazioni là, un PDF di 90 pagine che
nessuno ha tempo di leggere. Nel frattempo deve decidere.

**chatbotgbm** è l'assistente conversazionale di
[glioblastomamultiforme.it](https://www.glioblastomamultiforme.it): raccoglie
in un unico posto la conoscenza già pubblicata sul sito, le guide sui tumori
cerebrali e i registri ufficiali delle sperimentazioni cliniche, e risponde in
italiano o in inglese a chi sta cercando di orientarsi.

Sostituisce l'attuale chatbot *gliobot*, costruito su Voiceflow, che è chiuso,
non componibile e non permette né di usare un modello nostro né di tenere i
dati in Europa.

## Chi serviamo

- **Pazienti e familiari** — vogliono capire cosa succede adesso, quali sono le
  opzioni, se esiste uno studio clinico che li riguarda e dove si trova il
  centro più vicino. Spesso scrivono di sera, spaventati, con domande mal
  formulate. L'assistente deve funzionare lo stesso.
- **Caregiver e associazioni** — cercano informazioni pratiche da girare ad
  altri: criteri di accesso, centri, percorsi.
- **Chi gestisce il sito** — pubblica contenuti su WordPress e si aspetta che
  l'assistente li conosca senza dover fare nient'altro che pubblicarli.

## Cosa facciamo

1. **Rispondiamo solo su quello che possiamo verificare.** La conoscenza sta in
   una *LLM wiki*: non una copia del sito, ma pagine per entità e concetti che
   un LLM distilla dalle sorgenti e mantiene nel tempo, ciascuna con la
   citazione all'originale. Se la risposta non c'è, lo diciamo.
2. **Interroghiamo le fonti vive.** Sperimentazioni, centri e trattamenti
   arrivano dai registri ufficiali attraverso strumenti MCP, non dalla memoria
   del modello.
3. **Restiamo dentro i limiti.** Nessuna diagnosi, nessuna prescrizione,
   nessuna prognosi. Chi descrive un'emergenza viene indirizzato al 112 prima
   di ogni altra cosa.
4. **Teniamo i dati in Europa.** L'obiettivo è far girare l'intero sistema su
   infrastruttura europea con un modello open-weight nostro, senza inviare a
   terzi quello che i pazienti scrivono.

## Cosa non facciamo

- Non sostituiamo il medico curante, e lo diciamo quando serve — una riga, non
  un disclaimer legale che nessuno legge.
- Non produciamo consigli personalizzati su una terapia in corso.
- Non profiliamo le persone e non costruiamo identificativi persistenti.

## Riusabilità

Il dominio del glioblastoma è il primo caso d'uso, non l'unico. Il sistema è
diviso in due:

- un **motore** indipendente dal dominio (agente, wiki, strumenti MCP, widget,
  log, sicurezza);
- un **pack**: la configurazione di un dominio specifico — contenuti della
  wiki, prompt, server MCP, regole di sicurezza, aspetto del widget.

Aggiungere un secondo contesto (un'altra patologia, un'altra associazione, un
servizio interno) deve voler dire scrivere un nuovo pack, non toccare il
motore. Questo vincolo vale da subito: ogni scelta che lega il motore al
glioblastoma è un difetto di progetto, non una scorciatoia.

## Come sappiamo che funziona

- Una persona ottiene in una conversazione quello che oggi cerca in dieci
  pagine del sito.
- Le risposte sono tracciabili: ogni affermazione ha un link o un codice NCT.
- I log delle sessioni mostrano dove la conoscenza manca, e quelle lacune
  diventano nuovi contenuti sul sito.
- Nessun paziente riceve come attuale un'informazione che una fonte più
  recente ha superato.
- Voiceflow viene spento.
