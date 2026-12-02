/**
 * Il contratto degli eventi del backend, lato client.
 * Riferimento: docs/sse-contract.md
 */

export type ServerEvent =
  | { type: "meta"; v: number; session_id: string; turn_id: string }
  | { type: "token"; text: string }
  | { type: "tool_start"; tool: string; label: string }
  | { type: "tool_end"; tool: string; ok: boolean }
  | { type: "attesa"; secondi: number }
  | { type: "error"; code: string; message: string }
  | { type: "done" }
  | ({ type: "modulo" } & Modulo)
  | { type: string; [key: string]: unknown };

/** Un campo del modulo di un'azione, come lo descrive il backend. */
export interface Campo {
  nome: string;
  etichetta: string;
  tipo: "testo" | "testo_lungo" | "email" | "telefono" | "scelta" | "casella";
  obbligatorio: boolean;
  opzioni: string[];
  massimo: number;
}

/**
 * Il modulo di un'azione: il modello l'ha proposto, la persona lo controlla
 * e lo manda. Niente parte finche' non si preme «Manda».
 */
export interface Modulo {
  azione: string;
  token: string;
  campi: Campo[];
  valori: Record<string, string>;
  informativa: string;
  testo: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface StreamHandlers {
  onMeta?(sessionId: string, turnId: string): void;
  onToken?(text: string): void;
  onToolStart?(tool: string, label: string): void;
  onToolEnd?(tool: string, ok: boolean): void;
  /** Il servizio del modello e' occupato: il backend riprova fra `secondi`. */
  onAttesa?(secondi: number): void;
  onModulo?(modulo: Modulo): void;
  onError?(code: string, message: string): void;
  onDone?(): void;
}

/**
 * Legge la risposta in streaming di POST /chat.
 *
 * Non si puo' usare EventSource: fa solo GET e non permette di impostare
 * intestazioni, quindi non potrebbe mandare ne' i messaggi ne' il token.
 *
 * Garanzia verso il chiamante: esattamente uno fra onDone e onError viene
 * invocato, sempre. Se il flusso si interrompe senza chiudere il turno, e'
 * questo strato a chiudere, altrimenti l'interfaccia resterebbe in attesa.
 */
export async function streamChat(
  apiUrl: string,
  token: string,
  messages: ChatMessage[],
  sessionId: string,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let closed = false;
  const close = (code?: string, message?: string) => {
    if (closed) return;
    closed = true;
    if (code) handlers.onError?.(code, message ?? "");
    else handlers.onDone?.();
  };

  let response: Response;
  try {
    response = await fetch(`${apiUrl.replace(/\/$/, "")}/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Installation-Token": token,
      },
      body: JSON.stringify({ messages, session_id: sessionId }),
      signal,
    });
  } catch (error) {
    close("network", `Non riesco a contattare il servizio. ${describe(error)}`);
    return;
  }

  if (!response.ok || !response.body) {
    close("http", `Il servizio ha risposto ${response.status}.`);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // Gli eventi sono separati da una riga vuota; l'ultimo pezzo puo'
      // essere incompleto e resta nel buffer fino al prossimo giro.
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";

      for (const block of blocks) {
        for (const line of block.split("\n")) {
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (!payload) continue;

          let event: ServerEvent;
          try {
            event = JSON.parse(payload) as ServerEvent;
          } catch {
            continue;
          }

          switch (event.type) {
            case "meta":
              handlers.onMeta?.(
                (event as { session_id: string }).session_id,
                (event as { turn_id: string }).turn_id,
              );
              break;
            case "token":
              handlers.onToken?.((event as { text: string }).text);
              break;
            case "tool_start":
              handlers.onToolStart?.(
                (event as { tool: string }).tool,
                (event as { label: string }).label,
              );
              break;
            case "tool_end":
              handlers.onToolEnd?.(
                (event as { tool: string }).tool,
                (event as { ok: boolean }).ok !== false,
              );
              break;
            case "attesa": {
              const secondi = Number((event as { secondi: unknown }).secondi);
              handlers.onAttesa?.(Number.isFinite(secondi) ? secondi : 0);
              break;
            }
            case "modulo": {
              const m = leggiModulo(event as Record<string, unknown>);
              if (m) handlers.onModulo?.(m);
              break;
            }
            case "error":
              close(
                (event as { code: string }).code,
                (event as { message: string }).message,
              );
              break;
            case "done":
              close();
              break;
            default:
              // Un evento sconosciuto si ignora: il backend puo' aggiungerne
              // senza rompere i widget gia' installati sui siti.
              break;
          }
        }
      }
    }
  } catch (error) {
    close("network", `Connessione interrotta. ${describe(error)}`);
    return;
  }

  // Il flusso e' finito senza done ne' error: chiudiamo noi.
  close("truncated", "La risposta si e' interrotta prima di concludersi.");
}

function describe(error: unknown): string {
  if (error instanceof DOMException && error.name === "AbortError") return "Richiesta annullata.";
  return error instanceof Error ? error.message : String(error);
}

export interface Aspetto {
  nome?: string;
  sottotitolo?: string;
  pulsante?: string;
  colore?: string;
  colore_testo?: string;
  forma?: string;
}

/** Cio' che sta nella pagina «Informazioni e privacy»: tutto del pack e dei profili. */
export interface Informazioni {
  privacy: string;
  privacy_link: string;
  altro: string;
}

/** Un modello in uso: a cosa serve, chi lo fa girare e dove. */
export interface DoveGira {
  uso: "chatbot" | "wiki";
  fornitore: string;
  paese: string;
}

export interface Benvenuto {
  saluto: string;
  avvertenza: string;
  aspetto: Aspetto;
  informazioni: Informazioni;
  modelli: DoveGira[];
  domande: string[];
}

/**
 * Cosa si legge prima di scrivere.
 *
 * Il testo e' del pack, non del widget: chi pubblica decide cosa dire senza
 * ricompilare niente. Se il servizio non risponde, il widget usa il suo
 * saluto e non mostra nessuna avvertenza — dirla sbagliata sarebbe peggio
 * che non dirla.
 */
export async function leggiBenvenuto(
  apiUrl: string,
  token: string,
): Promise<Benvenuto | null> {
  try {
    const response = await fetch(`${apiUrl.replace(/\/$/, "")}/benvenuto`, {
      headers: { "X-Installation-Token": token },
    });
    if (!response.ok) return null;
    const dati = (await response.json()) as Partial<Benvenuto>;
    return {
      saluto: typeof dati.saluto === "string" ? dati.saluto : "",
      avvertenza: typeof dati.avvertenza === "string" ? dati.avvertenza : "",
      aspetto: soloTesti(dati.aspetto),
      informazioni: leggiInformazioni(dati.informazioni),
      modelli: leggiModelli(dati.modelli),
      domande: Array.isArray(dati.domande)
        ? dati.domande.filter((d): d is string => typeof d === "string" && d.trim() !== "").slice(0, 4)
        : [],
    };
  } catch {
    return null;
  }
}

function leggiInformazioni(valore: unknown): Informazioni {
  const testi = soloTesti(valore) as Record<string, string>;
  const link = testi.privacy_link ?? "";
  return {
    privacy: testi.privacy ?? "",
    // Solo un indirizzo web diventa un collegamento: niente `javascript:`.
    privacy_link: /^https?:\/\/[^\s]+$/.test(link) ? link : "",
    altro: testi.altro ?? "",
  };
}

function leggiModelli(valore: unknown): DoveGira[] {
  if (!Array.isArray(valore)) return [];
  const fuori: DoveGira[] = [];
  for (const voce of valore) {
    const m = soloTesti(voce) as Record<string, string>;
    // Anche vuoto si tiene: dice che la wiki ha un modello suo. La pagina
    // salta le righe vuote.
    if (m.uso !== "chatbot" && m.uso !== "wiki") continue;
    fuori.push({ uso: m.uso, fornitore: m.fornitore ?? "", paese: m.paese ?? "" });
  }
  return fuori;
}

/** Tiene solo i campi di testo: cio' che arriva dalla rete non si usa alla cieca. */
function soloTesti(valore: unknown): Aspetto {
  if (!valore || typeof valore !== "object") return {};
  const fuori: Record<string, string> = {};
  for (const [k, v] of Object.entries(valore as Record<string, unknown>)) {
    if (typeof v === "string" && v.trim()) fuori[k] = v.trim();
  }
  return fuori as Aspetto;
}

/**
 * Il pollice su o giu' sotto una risposta: l'id del turno e il valore, e
 * nient'altro. Se non arriva pazienza: chi l'ha dato non deve vedere errori.
 */
export async function mandaFeedback(
  apiUrl: string,
  token: string,
  turno: string,
  valore: "su" | "giu",
): Promise<void> {
  try {
    await fetch(`${apiUrl.replace(/\/$/, "")}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Installation-Token": token },
      body: JSON.stringify({ turno, valore }),
    });
  } catch {
    /* ignorato di proposito */
  }
}

const TIPI = ["testo", "testo_lungo", "email", "telefono", "scelta", "casella"];

/** Il modulo come arriva dalla rete, tenendo solo cio' che ha la forma giusta. */
function leggiModulo(e: Record<string, unknown>): Modulo | null {
  if (typeof e.token !== "string" || typeof e.azione !== "string" || !Array.isArray(e.campi)) return null;
  const campi: Campo[] = [];
  for (const grezzo of e.campi) {
    const c = grezzo as Record<string, unknown>;
    if (typeof c?.nome !== "string" || !TIPI.includes(String(c.tipo))) continue;
    campi.push({
      nome: c.nome,
      etichetta: typeof c.etichetta === "string" ? c.etichetta : c.nome,
      tipo: c.tipo as Campo["tipo"],
      obbligatorio: c.obbligatorio === true,
      opzioni: Array.isArray(c.opzioni) ? c.opzioni.filter((o): o is string => typeof o === "string") : [],
      massimo: typeof c.massimo === "number" ? c.massimo : 0,
    });
  }
  const valori: Record<string, string> = {};
  if (e.valori && typeof e.valori === "object") {
    for (const [k, v] of Object.entries(e.valori as Record<string, unknown>)) {
      if (typeof v === "string") valori[k] = v;
    }
  }
  return {
    azione: e.azione,
    token: e.token,
    campi,
    valori,
    informativa: typeof e.informativa === "string" ? e.informativa : "",
    testo: typeof e.testo === "string" ? e.testo : "",
  };
}

export interface EsitoConferma {
  ok: boolean;
  messaggio: string;
  errori: Record<string, string>;
  /** Il modulo non vale piu' (gia' mandato, scaduto): non si riprova. */
  chiuso: boolean;
}

/** «Manda»: il backend controlla, e solo allora l'azione parte. */
export async function confermaAzione(
  apiUrl: string,
  token: string,
  sessionId: string,
  modulo: Modulo,
  valori: Record<string, string | boolean>,
): Promise<EsitoConferma> {
  try {
    const r = await fetch(`${apiUrl.replace(/\/$/, "")}/azione/conferma`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Installation-Token": token },
      body: JSON.stringify({ token: modulo.token, session_id: sessionId, valori }),
    });
    const dati = (await r.json().catch(() => ({}))) as Partial<EsitoConferma>;
    return {
      ok: r.ok && dati.ok === true,
      messaggio: typeof dati.messaggio === "string" ? dati.messaggio
        : r.status === 429 ? "Troppe richieste: riprova fra un minuto." : `Il servizio ha risposto ${r.status}.`,
      errori: dati.errori && typeof dati.errori === "object" ? dati.errori : {},
      chiuso: r.status === 409,
    };
  } catch (error) {
    return { ok: false, messaggio: `Non riesco a contattare il servizio. ${describe(error)}`, errori: {}, chiuso: false };
  }
}
