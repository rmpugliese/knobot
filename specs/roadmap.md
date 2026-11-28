# Roadmap

Cosa è fatto, in breve, e cosa resta. Ogni fase nuova ha la sua spec in
`specs/YYYY-MM-DD-<nome>/`: requisiti, piano e validazione.

## Fatto

- [x] Il motore: API in streaming (SSE), client per qualsiasi servizio
      compatibile con le API di OpenAI, widget da incorporare in un sito
- [x] Le sorgenti: WordPress, sitemap, elenchi di indirizzi e PDF, con la
      provenienza fino alla pagina
- [x] La LLM wiki: distillazione delle sorgenti, mappa, controllo, e il
      recupero delle pagine per ogni domanda
- [x] Le risposte verificate sulle fonti, i guardrail del pack, il
      bilinguismo
- [x] Gli strumenti MCP, dichiarati dal pack, e le azioni con conferma
      (l'email)
- [x] Il registro delle conversazioni, senza dati di contatto, con export e
      cancellazione
- [x] Il cruscotto: configurare, capire, misurare
- [x] Il riuso: un pack per chatbot, il motore senza parole di dominio
- [x] I profili del modello, uno per il chatbot e uno per la wiki
- [x] Gli avvisi per chi scrive: AI Act (art. 50), legge 132/2025, privacy
- [x] I tentativi quando il servizio del modello è occupato
- [x] Il contenitore: una cartella dati per chatbot, la prima configurazione
      dal browser, il pack importato come archivio

## Fase 13 — Modello e dati in Europa

- [ ] Servizio del modello con Ollama o LM Studio
- [ ] La scelta per la produzione: un modello proprio, o un provider europeo
      con il contratto sul trattamento dei dati e la conservazione delle
      richieste verificati
- [ ] Nessun dato di conversazione fuori dall'Europa, verificato

## Fase 14 — Produzione

- [ ] La prova sul VPS, seguendo `docs/installazione.md`
- [ ] Il primo chatbot in produzione, e la prova estesa per capire cosa
      semplificare
- [ ] Il widget nel sito, seguendo `docs/wordpress.md`
