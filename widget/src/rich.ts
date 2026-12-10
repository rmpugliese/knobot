/**
 * Rende leggibile la risposta: grassetto, corsivo, elenchi, collegamenti cliccabili.
 *
 * È un markdown deliberatamente parziale. Sostiene ciò che il modello produce
 * davvero — contato sulle risposte dei casi di misura: grassetto, elenchi
 * puntati e numerati — e nient'altro. Un rendering completo aggiungerebbe
 * superficie e casi da sbagliare per costrutti che non arrivano mai.
 *
 * Il testo viene da un modello, quindi non finisce MAI in `innerHTML`: il DOM
 * si costruisce nodo per nodo, così niente di ciò che il modello scrive può
 * diventare markup. È la stessa regola per cui il backend verifica che gli
 * indirizzi citati vengano da pagine davvero recuperate: lì non ci si fida del
 * contenuto, qui non ci si fida della forma.
 */

// Un collegamento markdown, un grassetto oppure un indirizzo nudo: si
// scorrono in ordine di comparsa, così `**[testo](url)**` non spezza nessuno
// dei due. Gli indirizzi nudi arrivano dai risultati del registro, copiati
// com'erano: senza questo restavano testo da copiare a mano.
// Il corsivo viene per ultimo: `**` si prova prima, e un asterisco seguito o
// preceduto da uno spazio non apre né chiude niente, così «5 * 3» resta com'è.
// Il modello lo usa nelle sedi degli studi: «*Sedi*: Milano».
const INLINE = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|\*\*([^*\n]+)\*\*|(https?:\/\/[^\s<>()\[\]]+)|\*([^*\s](?:[^*\n]*[^*\s])?)\*/g;

// La punteggiatura che chiude una frase non fa parte dell'indirizzo.
const CODA = /[.,;:!?»"']+$/;

const PUNTO = /^\s*[-*•]\s+(.*)$/;
const NUMERO = /^\s*\d+[.)]\s+(.*)$/;

/** Solo http e https: uno schema diverso in un href è un vettore, non un link. */
function sicuro(url: string): boolean {
  try {
    const schema = new URL(url).protocol;
    return schema === "http:" || schema === "https:";
  } catch {
    return false;
  }
}

function ancora(testo: string, url: string): HTMLAnchorElement {
  const a = document.createElement("a");
  a.textContent = testo;
  a.href = url;
  // Chi legge sta seguendo un discorso: l'articolo si apre accanto, non al
  // posto della conversazione.
  a.target = "_blank";
  // `noopener` impedisce alla pagina aperta di toccare questa; `noreferrer`
  // evita di dire al sito da dove si arriva.
  a.rel = "noopener noreferrer";
  return a;
}

/** Riempie `dove` con il testo di una riga, sciogliendo link e grassetto. */
function inline(dove: HTMLElement, riga: string): void {
  let ultimo = 0;
  // Una copia per chiamata: un'espressione con /g ricorda dove e' arrivata,
  // e il grassetto richiama questa funzione per i collegamenti che contiene.
  // Con l'espressione condivisa, la chiamata interna la riportava a zero e
  // quella esterna ricominciava da capo, all'infinito.
  const cerca = new RegExp(INLINE.source, "g");
  let match: RegExpExecArray | null;
  while ((match = cerca.exec(riga)) !== null) {
    if (match.index > ultimo) {
      dove.appendChild(document.createTextNode(riga.slice(ultimo, match.index)));
    }
    const [intero, etichetta, url, grassetto, nudo, corsivo] = match;
    if (corsivo !== undefined) {
      const em = document.createElement("em");
      inline(em, corsivo);
      dove.appendChild(em);
    } else if (nudo !== undefined) {
      const coda = nudo.match(CODA)?.[0] ?? "";
      const indirizzo = nudo.slice(0, nudo.length - coda.length);
      if (sicuro(indirizzo)) {
        dove.appendChild(ancora(indirizzo, indirizzo));
        if (coda) dove.appendChild(document.createTextNode(coda));
      } else {
        dove.appendChild(document.createTextNode(nudo));
      }
    } else if (grassetto !== undefined) {
      const b = document.createElement("strong");
      // Dentro il grassetto puo' esserci un collegamento — `**[NCT01](url)**`
      // e' come il modello scrive i codici — e deve restare cliccabile.
      inline(b, grassetto);
      dove.appendChild(b);
    } else if (sicuro(url)) {
      dove.appendChild(ancora(etichetta, url));
    } else {
      dove.appendChild(document.createTextNode(intero));
    }
    ultimo = match.index + intero.length;
  }
  if (ultimo < riga.length) {
    dove.appendChild(document.createTextNode(riga.slice(ultimo)));
  }
}

function elenco(tag: "ul" | "ol", voci: string[]): HTMLElement {
  const lista = document.createElement(tag);
  lista.className = "kb-lista";
  for (const voce of voci) {
    const li = document.createElement("li");
    inline(li, voce);
    lista.appendChild(li);
  }
  return lista;
}

/** Riscrive il contenuto della bolla a partire dal testo completo. */
export function render(bubble: HTMLElement, testo: string): void {
  bubble.textContent = "";
  const righe = testo.split("\n");
  let i = 0;

  while (i < righe.length) {
    const riga = righe[i];

    if (!riga.trim()) {
      i += 1;
      continue;
    }

    const regola = PUNTO.test(riga) ? PUNTO : NUMERO.test(riga) ? NUMERO : null;
    if (regola) {
      // Righe di elenco consecutive fanno una lista sola, anche quando il
      // modello non lascia la riga vuota prima.
      const voci: string[] = [];
      while (i < righe.length) {
        const m = regola.exec(righe[i]);
        if (!m) break;
        voci.push(m[1]);
        i += 1;
      }
      bubble.appendChild(elenco(regola === PUNTO ? "ul" : "ol", voci));
      continue;
    }

    // Un paragrafo: le righe fino alla prossima riga vuota o al prossimo
    // elenco. Gli a capo dentro un paragrafo non sono interruzioni.
    const parti: string[] = [];
    while (
      i < righe.length &&
      righe[i].trim() &&
      !PUNTO.test(righe[i]) &&
      !NUMERO.test(righe[i])
    ) {
      parti.push(righe[i].trim());
      i += 1;
    }
    const p = document.createElement("div");
    p.className = "kb-p";
    inline(p, parti.join(" "));
    bubble.appendChild(p);
  }
}
