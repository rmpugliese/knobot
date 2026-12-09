/**
 * Stili del widget, dentro il suo shadow root.
 *
 * I selettori del sito non entrano nello shadow root, ma le proprieta'
 * ereditate si': un `body { line-height: 3; color: red }` del tema arriverebbe
 * fino alle bolle. `:host { all: initial }` le azzera, e da li' ogni misura e'
 * del widget. Solo il font si eredita dal sito, perche' il widget sembri suo.
 *
 * Le misure sono in px, non in rem: rem si riferisce al <html> del sito, e un
 * tema con `html { font-size: 62.5% }` rimpicciolirebbe tutto.
 */
export const CSS = `
:host { all: initial; }

*, *::before, *::after { box-sizing: border-box; }

[hidden] { display: none !important; }

.kb-root {
  --kb-accent: #3a4f7a;
  --kb-accent-ink: #ffffff;
  --kb-surface: #ffffff;
  --kb-surface-2: #f1f3f7;
  --kb-ink: #15171c;
  --kb-ink-2: #4a5160;
  --kb-line: #dfe3ea;
  position: fixed;
  right: 20px;
  bottom: 20px;
  /* Il massimo. Certi temi lo usano per la testata fissa: a parita' vince
     chi viene dopo nella pagina, e l'host del widget e' l'ultimo del body. */
  z-index: 2147483647;
  font-family: inherit;
  font-size: 15px;
  line-height: 1.5;
  color: var(--kb-ink);
}

.kb-launcher {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 0;
  border-radius: 999px;
  padding: 12px 18px;
  background: var(--kb-accent);
  color: var(--kb-accent-ink);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 6px 20px rgba(20, 25, 40, 0.22);
}

.kb-launcher:hover { filter: brightness(1.08); }
.kb-launcher-icona { display: none; line-height: 0; }
.kb-forma-icona .kb-launcher-icona,
.kb-forma-icona_e_testo .kb-launcher-icona { display: inline-flex; }
.kb-forma-icona .kb-launcher-testo { display: none; }
/* L'icona sola: un cerchio, come ci si aspetta da una chat. */
.kb-launcher.kb-forma-icona {
  width: 60px;
  height: 60px;
  padding: 0;
  justify-content: center;
}
.kb-forma-icona .kb-launcher-icona svg { width: 30px; height: 30px; }
.kb-launcher[hidden] { display: none; }

/* Il focus si vede sempre, su qualunque sfondo. */
button:focus-visible, textarea:focus-visible, a:focus-visible,
input:focus-visible, select:focus-visible {
  outline: 2px solid var(--kb-accent);
  outline-offset: 2px;
}
.kb-header button:focus-visible { outline-color: var(--kb-accent-ink); }

.kb-panel {
  display: flex;
  flex-direction: column;
  width: 380px;
  max-width: calc(100vw - 40px);
  height: 560px;
  max-height: calc(100vh - 40px);
  background: var(--kb-surface);
  border: 1px solid var(--kb-line);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 18px 48px rgba(20, 25, 40, 0.24);
}

.kb-panel[hidden] { display: none; }

.kb-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  background: var(--kb-accent);
  color: var(--kb-accent-ink);
}

.kb-title { font-weight: 600; }
.kb-subtitle { font-size: 12px; opacity: 0.82; }

.kb-close {
  min-width: 44px;
  min-height: 44px;
  margin: -10px -8px -10px 0;
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 22px;
  line-height: 1;
  cursor: pointer;
  padding: 2px 6px;
  border-radius: 6px;
}

.kb-close:hover { background: rgba(255, 255, 255, 0.16); }

.kb-log {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: var(--kb-surface);
}

.kb-msg {
  max-width: 85%;
  padding: 10px 13px;
  border-radius: 12px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.kb-msg-user {
  align-self: flex-end;
  background: var(--kb-accent);
  color: var(--kb-accent-ink);
  border-bottom-right-radius: 4px;
}

.kb-msg-assistant {
  align-self: flex-start;
  background: var(--kb-surface-2);
  border-bottom-left-radius: 4px;
}

/* I paragrafi di una risposta: il primo e l'ultimo non aggiungono spazio,
   così la bolla non cresce a vuoto. */
.kb-p { margin: 0 0 .6em; }
.kb-p:last-child { margin-bottom: 0; }

/* Gli elenchi rientrano quanto basta a leggersi come elenchi, senza il
   rientro da documento che in una bolla stretta spreca metà larghezza. */
.kb-lista { margin: 0 0 .6em; padding-left: 1.25em; }
.kb-lista:last-child { margin-bottom: 0; }
.kb-lista li { margin: 0 0 .25em; }
.kb-lista li:last-child { margin-bottom: 0; }

.kb-msg strong { font-weight: 650; }

/* Il collegamento è il rimando per approfondire: deve vedersi che è cliccabile
   anche a chi non passa il mouse, e restare leggibile dentro una frase. */
.kb-msg a {
  color: inherit;
  text-decoration: underline;
  text-underline-offset: 2px;
  text-decoration-thickness: 1px;
  word-break: break-word;
}
.kb-msg a:hover,
.kb-msg a:focus-visible {
  text-decoration-thickness: 2px;
}

/* L'attesa raccontata: i passi del turno, uno sotto l'altro. Sta fra la
   conversazione e il campo di testo, e sparisce quando arriva la risposta. */
.kb-passi {
  padding: 4px 16px 10px;
  font-size: 13px;
  color: var(--kb-ink-2);
  background: var(--kb-surface);
}

.kb-elenco-passi {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.kb-passo {
  display: flex;
  align-items: center;
  gap: 8px;
  line-height: 1.4;
}

.kb-passo-in-corso { color: var(--kb-ink); }

.kb-passo-tempo { color: var(--kb-ink-2); font-variant-numeric: tabular-nums; }
.kb-passo-nota { color: var(--kb-ink-2); }

/* Larga come il pallino, cosi' le righe restano allineate. */
.kb-spunta {
  width: 7px;
  display: inline-flex;
  justify-content: center;
  font-size: 11px;
  color: var(--kb-accent);
}

.kb-spiegazione {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.45;
}

/* Si legge solo con uno screen reader. */
.kb-solo-lettori {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

.kb-dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--kb-accent);
  animation: kb-pulse 1.1s ease-in-out infinite;
}

@keyframes kb-pulse {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}

@media (prefers-reduced-motion: reduce) {
  .kb-dot { animation: none; opacity: 0.7; }
}

/* L'avvertenza del benvenuto. Non e' una bolla: chi la legge deve capire
   che non gliel'ha scritta l'assistente, e' come e' fatto il servizio. */
.kb-avvertenza {
  align-self: stretch;
  font-size: 12px;
  line-height: 1.45;
  color: var(--kb-ink-2);
  padding: 8px 2px 0;
  border-top: 1px solid var(--kb-line);
}

.kb-error {
  align-self: stretch;
  font-size: 13px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fdf0ec;
  border: 1px solid #f0cfc3;
  color: #8a3520;
}

.kb-form {
  display: flex;
  gap: 8px;
  padding: 12px;
  border-top: 1px solid var(--kb-line);
  background: var(--kb-surface);
}

.kb-input {
  flex: 1;
  resize: none;
  border: 1px solid var(--kb-line);
  border-radius: 8px;
  padding: 9px 11px;
  font: inherit;
  color: inherit;
  background: var(--kb-surface);
  max-height: 120px;
}

.kb-input:focus-visible {
  outline: 2px solid var(--kb-accent);
  outline-offset: 1px;
}

.kb-send {
  min-height: 44px;
  border: 0;
  border-radius: 8px;
  padding: 0 16px;
  background: var(--kb-accent);
  color: var(--kb-accent-ink);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}

.kb-send:disabled { opacity: 0.5; cursor: default; }

/* «Informazioni e privacy»: una riga piccola sotto il campo, che non ruba
   spazio alla conversazione. */
.kb-piede {
  display: flex;
  justify-content: center;
  padding: 0 12px 6px;
  background: var(--kb-surface);
}
.kb-info-link {
  min-height: 32px;
  border: 0;
  background: transparent;
  color: var(--kb-ink-2);
  font: inherit;
  font-size: 12px;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: 6px;
}
.kb-info-link:hover { color: var(--kb-ink); }
.kb-info-link:focus-visible,
.kb-info-torna:focus-visible,
.kb-info-completa:focus-visible,
.kb-info-titolo:focus-visible {
  outline: 2px solid var(--kb-accent);
  outline-offset: 2px;
}

/* La pagina prende il posto della conversazione, che resta sotto, intera. */
.kb-in-info .kb-log,
.kb-in-info .kb-passi,
.kb-in-info .kb-form,
.kb-in-info .kb-piede { display: none; }
.kb-info {
  flex: 1;
  overflow-y: auto;
  padding: 16px 18px 20px;
  background: var(--kb-surface);
  font-size: 14px;
  line-height: 1.5;
}
.kb-info[hidden] { display: none; }
.kb-info-titolo { margin: 0 0 12px; font-size: 17px; font-weight: 600; color: var(--kb-ink); }
.kb-info-parte { margin: 0 0 16px; }
.kb-info-sotto {
  margin: 0 0 4px;
  font-size: 13px;
  font-weight: 600;
  color: var(--kb-ink);
}
.kb-info-testo { margin: 0 0 6px; color: var(--kb-ink-2); white-space: pre-wrap; overflow-wrap: anywhere; }
.kb-info-modelli { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 10px; }
.kb-info-modelli li { display: flex; flex-direction: column; color: var(--kb-ink-2); }
.kb-info-uso { color: var(--kb-ink); }
.kb-info-completa { color: var(--kb-accent); font-weight: 600; }
.kb-info-torna {
  min-height: 44px;
  margin-top: 4px;
  border: 1px solid var(--kb-line);
  border-radius: 8px;
  padding: 0 16px;
  background: var(--kb-surface);
  color: var(--kb-ink);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
.kb-info-torna:hover { background: var(--kb-surface-2); }

.kb-launcher { min-height: 44px; }

/* Le domande iniziali: bottoni che vanno a capo, sotto il saluto. */
.kb-domande {
  align-self: stretch;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 2px 0 6px;
}
.kb-domanda {
  min-height: 44px;
  max-width: 100%;
  border: 1px solid var(--kb-accent);
  border-radius: 999px;
  padding: 8px 14px;
  background: var(--kb-surface);
  color: var(--kb-ink);
  font: inherit;
  font-size: 14px;
  text-align: left;
  cursor: pointer;
}
.kb-domanda:hover { background: var(--kb-surface-2); }

/* «Ti è stata utile?»: piccolo, sotto la bolla, senza rubare la scena. */
.kb-utile {
  align-self: flex-start;
  display: flex;
  align-items: center;
  gap: 2px;
  margin-top: -6px;
  font-size: 12px;
  color: var(--kb-ink-2);
}
.kb-utile-domanda { margin-right: 4px; }
.kb-pollice {
  min-width: 44px;
  min-height: 44px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  font-size: 18px;
  cursor: pointer;
}
.kb-pollice:hover { background: var(--kb-surface-2); }

/* Il telefono: sotto i 480 px il pannello occupa lo schermo. Altezza e
   posizione seguono l'area visibile (--kb-altezza, --kb-alto, scritte dal
   widget), cosi' la tastiera non copre il campo di testo. */
@media (max-width: 480px) {
  .kb-root {
    right: max(16px, env(safe-area-inset-right));
    bottom: max(16px, env(safe-area-inset-bottom));
  }
  .kb-root.kb-aperto {
    inset: var(--kb-alto, 0) 0 auto 0;
  }
  .kb-aperto .kb-panel {
    width: 100vw;
    max-width: none;
    height: var(--kb-altezza, 100dvh);
    max-height: none;
    border: 0;
    border-radius: 0;
    box-shadow: none;
  }
  .kb-aperto .kb-header { padding-top: max(14px, env(safe-area-inset-top)); }
  .kb-aperto .kb-piede { padding-bottom: max(6px, env(safe-area-inset-bottom)); }
  .kb-aperto .kb-info { padding-bottom: max(20px, env(safe-area-inset-bottom)); }
  /* Sotto i 16 px iOS fa zoom sul campo e non torna indietro. */
  .kb-input { font-size: 16px; }
}

/* Il modulo di un'azione: un messaggio da controllare e mandare. */
.kb-modulo {
  align-self: stretch;
  margin: 4px 0 8px;
  padding: 14px;
  border: 1px solid var(--kb-line);
  border-radius: 12px;
  background: var(--kb-surface);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.kb-campo { display: flex; flex-direction: column; gap: 4px; }
.kb-campo label { font-size: 13px; font-weight: 600; color: var(--kb-ink); }
.kb-campo-casella label { display: flex; gap: 8px; align-items: flex-start; font-weight: 400; font-size: 14px; }
.kb-campo-casella input { margin-top: 3px; width: 18px; height: 18px; flex: none; }
.kb-campo-input {
  font: inherit;
  font-size: 15px;
  color: var(--kb-ink);
  background: var(--kb-surface);
  border: 1px solid var(--kb-line);
  border-radius: 8px;
  padding: 8px 10px;
  width: 100%;
}
textarea.kb-campo-input { resize: vertical; min-height: 90px; }
.kb-campo-input[aria-invalid="true"] { border-color: #b3261e; }
.kb-campo-errore { font-size: 13px; color: #b3261e; }
.kb-informativa, .kb-modulo-nota { margin: 0; font-size: 13px; color: var(--kb-ink-2); }
.kb-modulo-esito { margin: 0; font-size: 14px; color: #b3261e; }
.kb-modulo-azioni { display: flex; gap: 8px; }
.kb-modulo-manda, .kb-modulo-annulla {
  font: inherit; font-weight: 600; border-radius: 8px; padding: 8px 16px; cursor: pointer;
}
.kb-modulo-manda { background: var(--kb-accent); color: var(--kb-accent-ink); border: 0; }
.kb-modulo-manda[disabled] { opacity: 0.6; cursor: default; }
.kb-modulo-annulla { background: transparent; color: var(--kb-ink-2); border: 1px solid var(--kb-line); }
.kb-modulo-fatto {
  align-self: stretch; margin: 4px 0 8px; padding: 10px 12px; border-radius: 10px;
  background: var(--kb-surface-2); font-size: 14px;
}
@media (max-width: 480px) { .kb-campo-input { font-size: 16px; } }

/* Incorporata in un elemento della pagina (data-container): la chat ne prende
   tutto lo spazio e scorre con la pagina, senza galleggiare sopra. Se
   l'elemento non ha un'altezza, ne tiene una minima per restare usabile. */
.kb-root.kb-incorporato {
  position: relative;
  inset: auto;
  z-index: auto;
  height: 100%;
}
.kb-incorporato .kb-panel {
  width: 100%;
  max-width: none;
  height: 100%;
  min-height: 480px;
  max-height: none;
  box-shadow: none;
}
`;
