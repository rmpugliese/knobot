import {
  confermaAzione, leggiBenvenuto, mandaFeedback, streamChat,
  type Aspetto, type Benvenuto, type Campo, type ChatMessage, type DoveGira, type Modulo,
} from "./protocol";
import { CSS } from "./styles";
import { render } from "./rich";

export interface WidgetOptions {
  apiUrl: string;
  token: string;
  // Tutti facoltativi. Quelli dati qui (o con data-* sullo script) vincono
  // sull'aspetto del pack; quelli assenti li prende dal pack.
  title?: string;
  subtitle?: string;
  greeting?: string;
  launcher?: string;
  // La forma del pulsante: "testo", "icona" o "icona_e_testo".
  shape?: string;
  color?: string;
  colorText?: string;
  // Dove disegnare la chat dentro la pagina, come selettore CSS ("#gliobot").
  // Con questo il widget non ha pulsante: la chat riempie quell'elemento ed e'
  // sempre aperta. Se l'elemento non c'e', torna il pulsante in basso a destra.
  container?: string;
}

const FORME = ["testo", "icona", "icona_e_testo"];

/** Il fumetto del pulsante: disegnato qui, senza file da scaricare. */
const ICONA_SVG =
  '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">' +
  '<path fill="currentColor" d="M12 3C6.5 3 2 6.6 2 11c0 2.4 1.3 4.5 3.4 6L4.5 21l4.4-2.3c1 .2 2 .3 3.1.3 ' +
  '5.5 0 10-3.6 10-8s-4.5-8-10-8Zm-4 9.3a1.3 1.3 0 1 1 0-2.6 1.3 1.3 0 0 1 0 2.6Zm4 0a1.3 1.3 0 1 1 ' +
  '0-2.6 1.3 1.3 0 0 1 0 2.6Zm4 0a1.3 1.3 0 1 1 0-2.6 1.3 1.3 0 0 1 0 2.6Z"/></svg>';

/** Un colore che si puo' mettere in una variabile CSS senza sorprese. */
const COLORE = /^#[0-9a-fA-F]{3,8}$/;

/**
 * L'elemento che il widget aggiunge alla pagina: l'unico nel documento del
 * sito. Un nome proprio, non un `div`, perche' un tema che scrive
 * `div { padding: 40px }` non lo deve toccare.
 */
const HOST_TAG = "knobot-widget";

/**
 * Lo stile in linea dell'host. Quello che il tema scrive con `*` lo prende
 * anche l'host, e un `transform` o un `filter` su di lui rinchiuderebbe il
 * pannello, che e' `position: fixed`, dentro di se'. In linea e con
 * `!important` vince su qualunque foglio di stile del sito.
 */
const HOST_STYLE = [
  "all: initial !important",
  "display: block !important",
  "position: static !important",
  "transform: none !important",
  "filter: none !important",
  "contain: none !important",
  // Dopo `all: initial`, l'unica cosa che si prende dal sito: il suo font.
  "font-family: inherit !important",
].join(";");

export class ChatWidget {
  private readonly options: Required<WidgetOptions>;
  // Cio' che chi incorpora il widget ha scelto: vince sul pack.
  private readonly scelte: WidgetOptions;
  private titolo!: HTMLDivElement;
  private sottotitolo!: HTMLDivElement;
  private readonly history: ChatMessage[] = [];
  private sessionId: string;
  private busy = false;
  private controller: AbortController | null = null;

  private host!: HTMLElement;
  private root!: HTMLDivElement;
  private launcher!: HTMLButtonElement;
  private etichettaPulsante!: HTMLSpanElement;
  // Le domande iniziali, sotto il saluto: spariscono alla prima domanda.
  private domande: HTMLDivElement | null = null;
  private panel!: HTMLDivElement;
  private log!: HTMLDivElement;
  // L'attesa raccontata: un elenco di passi che cresce, quello in corso con
  // il pallino e i secondi, quelli fatti con la spunta. Roberto, provando:
  // «ci mette tanto tempo a rispondere… magari dando più feedback».
  private passi!: HTMLDivElement;
  private elencoPassi!: HTMLOListElement;
  private spiegazione!: HTMLParagraphElement;
  private annuncio!: HTMLDivElement;
  private passoInCorso: { voce: HTMLLIElement; tempo: HTMLSpanElement; da: number } | null = null;
  private inizioTurno = 0;
  private orologio: number | undefined;
  private greeting!: HTMLDivElement;
  // «Informazioni e privacy»: il collegamento in fondo e la pagina che apre,
  // dentro il pannello, al posto della conversazione, che resta dov'era.
  private infoLink!: HTMLButtonElement;
  private info!: HTMLDivElement;
  private dati: Benvenuto | null = null;
  private scorrimentoLog = 0;
  private input!: HTMLTextAreaElement;
  private send!: HTMLButtonElement;
  // Dentro un elemento della pagina invece che sopra: niente pulsante, niente
  // chiusura, nessun dialogo che trattiene il focus.
  private incorporato = false;

  constructor(options: WidgetOptions) {
    this.scelte = options;
    this.options = {
      title: "Assistente",
      subtitle: "",
      greeting: "Ciao. Scrivimi pure una domanda.",
      launcher: "Fai una domanda",
      shape: "testo",
      color: "",
      colorText: "",
      container: "",
      ...options,
    };
    this.sessionId = readSessionId();
    this.build();
  }

  // ---------- costruzione ----------

  private build(): void {
    // Tutto il widget sta in uno shadow root: il CSS del tema non entra, e
    // il suo non esce. Nel documento del sito resta solo l'host.
    this.host = document.createElement(HOST_TAG);
    this.host.setAttribute("style", HOST_STYLE);
    const shadow = this.host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CSS;
    shadow.appendChild(style);

    this.root = el("div", "kb-root");

    this.launcher = el("button", "kb-launcher");
    this.launcher.type = "button";
    const icona = el("span", "kb-launcher-icona");
    icona.innerHTML = ICONA_SVG;
    this.etichettaPulsante = text("span", "kb-launcher-testo", this.options.launcher);
    this.launcher.append(icona, this.etichettaPulsante);
    this.formaPulsante(this.options.shape);
    this.launcher.setAttribute("aria-haspopup", "dialog");
    this.launcher.setAttribute("aria-expanded", "false");
    this.launcher.setAttribute("aria-controls", "kb-pannello");
    this.launcher.addEventListener("click", () => this.open());

    this.panel = el("div", "kb-panel");
    this.panel.id = "kb-pannello";
    this.panel.hidden = true;
    this.panel.setAttribute("role", "dialog");
    this.panel.setAttribute("aria-label", this.options.title);
    this.panel.addEventListener("keydown", (event) => this.tasto(event));

    const header = el("div", "kb-header");
    const heading = el("div");
    this.titolo = text("div", "kb-title", this.options.title);
    this.sottotitolo = text("div", "kb-subtitle", this.options.subtitle);
    this.sottotitolo.hidden = !this.options.subtitle;
    heading.append(this.titolo, this.sottotitolo);
    const close = el("button", "kb-close");
    close.type = "button";
    close.setAttribute("aria-label", "Chiudi");
    close.textContent = "×";
    close.addEventListener("click", () => this.closePanel());
    header.append(heading, close);

    this.log = el("div", "kb-log");
    // La conversazione non si annuncia mentre arriva a pezzi: la risposta
    // verificata si annuncia intera, una volta, da `annuncio`.
    this.log.setAttribute("aria-live", "off");

    this.passi = el("div", "kb-passi");
    this.passi.hidden = true;
    this.elencoPassi = el("ol", "kb-elenco-passi");
    this.spiegazione = text(
      "p",
      "kb-spiegazione",
      "Le risposte vengono controllate sulle fonti prima di arrivare: ci vuole qualche secondo in più.",
    );
    this.spiegazione.hidden = true;
    this.passi.append(this.elencoPassi, this.spiegazione);
    // Per gli screen reader: si annuncia il cambio di passo, non i secondi.
    this.annuncio = el("div", "kb-solo-lettori");
    this.annuncio.setAttribute("role", "status");
    this.annuncio.setAttribute("aria-live", "polite");

    const form = el("form", "kb-form");
    this.input = el("textarea", "kb-input");
    this.input.rows = 1;
    this.input.placeholder = "Scrivi un messaggio";
    this.input.setAttribute("aria-label", "Scrivi un messaggio");
    this.input.addEventListener("keydown", (event) => {
      // Invio manda, Maiusc+Invio va a capo: è quello che la gente si aspetta
      // da una chat, e su mobile la tastiera mostra comunque il tasto invio.
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    this.send = el("button", "kb-send");
    this.send.type = "submit";
    this.send.textContent = "Invia";
    form.append(this.input, this.send);
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      void this.submit();
    });

    // Sempre visibile, in fondo: l'informativa si deve poter leggere in ogni
    // momento, non solo all'apertura.
    const piede = el("div", "kb-piede");
    this.infoLink = el("button", "kb-info-link");
    this.infoLink.type = "button";
    this.infoLink.textContent = "Informazioni e privacy";
    this.infoLink.setAttribute("aria-controls", "kb-info");
    this.infoLink.setAttribute("aria-expanded", "false");
    this.infoLink.addEventListener("click", () => this.apriInfo());
    piede.append(this.infoLink);

    this.info = el("div", "kb-info");
    this.info.id = "kb-info";
    this.info.hidden = true;

    this.panel.append(header, this.log, this.passi, this.info, this.annuncio, form, piede);
    this.root.append(this.panel, this.launcher);
    shadow.appendChild(this.root);

    const contenitore = this.contenitore();
    if (contenitore) {
      this.incorporato = true;
      this.host.setAttribute("style", `${HOST_STYLE};height: 100% !important`);
      this.root.classList.add("kb-incorporato");
      this.launcher.hidden = true;
      this.panel.hidden = false;
      // Una parte della pagina, non una finestra che si apre sopra.
      this.panel.setAttribute("role", "region");
      close.hidden = true;
      contenitore.appendChild(this.host);
    } else {
      document.body.appendChild(this.host);
    }

    this.colora(this.options.color, this.options.colorText);
    this.greeting = this.addMessage("assistant", this.options.greeting);
    void this.benvenuto();
  }

  /**
   * Il saluto e l'avvertenza arrivano dal pack, non dal widget.
   *
   * L'avvertenza si dice una volta, qui, e non sotto ogni risposta: ripetuta
   * a ogni messaggio si smette di leggerla dopo il secondo.
   */
  private async benvenuto(): Promise<void> {
    const dati = await leggiBenvenuto(this.options.apiUrl, this.options.token);
    if (!dati) return;
    this.dati = dati;
    this.vesti(dati.aspetto);
    if (dati.saluto && !this.scelte.greeting) this.greeting.textContent = dati.saluto;
    if (dati.avvertenza) {
      const nota = el("div", "kb-avvertenza");
      nota.textContent = dati.avvertenza.replace(/^_|_$/g, "");
      this.greeting.after(nota);
      this.scroll();
    }
    this.mostraDomande(dati.domande);
  }

  /**
   * Le domande iniziali: un clic la manda come se l'avessero scritta.
   * Solo a conversazione vuota: se qualcuno ha gia' scritto prima che il
   * benvenuto arrivasse, non compaiono piu'.
   */
  private mostraDomande(domande: string[]): void {
    if (!domande.length || this.history.length) return;
    const gruppo = el("div", "kb-domande");
    gruppo.setAttribute("role", "group");
    gruppo.setAttribute("aria-label", "Domande per cominciare");
    for (const domanda of domande) {
      const bottone = text("button", "kb-domanda", domanda);
      bottone.type = "button";
      bottone.addEventListener("click", () => {
        if (this.busy) return;
        this.input.value = domanda;
        void this.submit();
      });
      gruppo.append(bottone);
    }
    // Dopo l'avvertenza, se c'e': si legge prima, poi si sceglie.
    const ultimo = this.greeting.nextElementSibling?.classList.contains("kb-avvertenza")
      ? this.greeting.nextElementSibling
      : this.greeting;
    ultimo.after(gruppo);
    this.domande = gruppo;
    this.scroll();
  }

  private togliDomande(): void {
    this.domande?.remove();
    this.domande = null;
  }

  /**
   * Testo, icona, o tutti e due. Con l'icona sola il testo resta il nome
   * del pulsante per chi usa un lettore di schermo.
   */
  private formaPulsante(forma: string | undefined): void {
    const scelta = forma && FORME.includes(forma) ? forma : "testo";
    for (const f of FORME) this.launcher.classList.toggle(`kb-forma-${f}`, f === scelta);
    if (scelta === "icona") this.launcher.setAttribute("aria-label", this.etichettaPulsante.textContent ?? "");
    else this.launcher.removeAttribute("aria-label");
  }

  /** L'aspetto del pack, dove chi incorpora non ha scelto altro. */
  private vesti(aspetto: Aspetto): void {
    const nome = this.scelte.title ?? aspetto.nome;
    if (nome) {
      this.titolo.textContent = nome;
      this.panel.setAttribute("aria-label", nome);
    }
    const sotto = this.scelte.subtitle ?? aspetto.sottotitolo;
    if (sotto !== undefined) {
      this.sottotitolo.textContent = sotto;
      this.sottotitolo.hidden = !sotto;
    }
    const pulsante = this.scelte.launcher ?? aspetto.pulsante;
    if (pulsante) this.etichettaPulsante.textContent = pulsante;
    this.formaPulsante(this.scelte.shape ?? aspetto.forma);
    this.colora(
      this.scelte.color ?? aspetto.colore ?? "",
      this.scelte.colorText ?? aspetto.colore_testo ?? "",
    );
  }

  private colora(colore: string, testo: string): void {
    if (COLORE.test(colore)) this.root.style.setProperty("--kb-accent", colore);
    if (COLORE.test(testo)) this.root.style.setProperty("--kb-accent-ink", testo);
  }

  // ---------- apertura e chiusura ----------

  /** L'elemento della pagina che ospita la chat, se lo si e' chiesto e c'e'. */
  private contenitore(selettore = this.options.container): HTMLElement | null {
    if (!selettore) return null;
    let trovato: Element | null = null;
    try {
      trovato = document.querySelector(selettore);
    } catch {
      // Un selettore scritto male non deve togliere la chat dal sito.
    }
    if (trovato instanceof HTMLElement) return trovato;
    console.warn(`knobot: «${selettore}» non c'e' nella pagina, uso il pulsante in basso a destra`);
    return null;
  }

  /**
   * Un'applicazione che ridisegna le pagine (React, Vue) toglie l'elemento
   * quando si cambia pagina e ne crea uno nuovo quando si torna: la chat ci
   * rientra con la conversazione com'era.
   */
  ricolloca(selettore?: string): void {
    if (!this.incorporato) return;
    const contenitore = this.contenitore(selettore);
    if (contenitore && this.host.parentElement !== contenitore) contenitore.appendChild(this.host);
  }

  open(): void {
    // Incorporata e' gia' aperta: aprirla vuol dire andare a scrivere.
    if (this.incorporato) {
      this.input.focus();
      return;
    }
    this.panel.hidden = false;
    this.launcher.hidden = true;
    this.launcher.setAttribute("aria-expanded", "true");
    this.root.classList.add("kb-aperto");
    this.schermoIntero(true);
    this.input.focus();
  }

  closePanel(): void {
    if (this.incorporato) return;
    // Riaprendo si ritrova la conversazione, non la pagina Informazioni.
    if (!this.info.hidden) this.chiudiInfo(false);
    this.panel.hidden = true;
    this.launcher.hidden = false;
    this.launcher.setAttribute("aria-expanded", "false");
    this.root.classList.remove("kb-aperto");
    this.schermoIntero(false);
    // Il focus torna da dove era partito: chi usa la tastiera non deve
    // ritrovarsi in cima alla pagina.
    this.launcher.focus();
    // Una risposta a metà non serve più a nessuno: chiuderla libera il
    // backend invece di lasciarlo scrivere in un pannello che non si vede.
    this.controller?.abort();
  }

  /** Esc chiude; Tab gira dentro il pannello finche' e' aperto. */
  private tasto(event: KeyboardEvent): void {
    if (event.key === "Escape") {
      event.preventDefault();
      // Dalla pagina Informazioni, Esc torna alla conversazione.
      if (!this.info.hidden) this.chiudiInfo(true);
      else this.closePanel();
      return;
    }
    // Dentro la pagina il Tab deve poter uscire dalla chat.
    if (event.key !== "Tab" || this.incorporato) return;
    const fuocabili = [...this.panel.querySelectorAll<HTMLElement>(
      "button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), a[href]",
    )].filter((n) => !n.closest("[hidden]") && n.getClientRects().length > 0);
    if (!fuocabili.length) return;
    const primo = fuocabili[0];
    const ultimo = fuocabili[fuocabili.length - 1];
    const attivo = (this.host.shadowRoot?.activeElement ?? null) as HTMLElement | null;
    if (event.shiftKey && attivo === primo) {
      event.preventDefault();
      ultimo.focus();
    } else if (!event.shiftKey && attivo === ultimo) {
      event.preventDefault();
      primo.focus();
    }
  }

  // ---------- informazioni e privacy ----------

  /**
   * La pagina con l'avvertenza, dove girano i modelli, la privacy e il resto.
   * Si compone a ogni apertura da cio' che ha dato il benvenuto: un testo
   * vuoto non lascia un titolo senza niente sotto.
   */
  private apriInfo(): void {
    this.scorrimentoLog = this.log.scrollTop;
    this.info.replaceChildren(...this.paginaInfo());
    this.info.hidden = false;
    this.panel.classList.add("kb-in-info");
    this.infoLink.setAttribute("aria-expanded", "true");
    this.info.querySelector<HTMLElement>(".kb-info-titolo")?.focus();
  }

  private chiudiInfo(fuoco: boolean): void {
    this.info.hidden = true;
    this.panel.classList.remove("kb-in-info");
    this.infoLink.setAttribute("aria-expanded", "false");
    this.log.scrollTop = this.scorrimentoLog;
    if (fuoco) this.infoLink.focus();
  }

  private paginaInfo(): HTMLElement[] {
    const titolo = text("h2", "kb-info-titolo", "Informazioni e privacy");
    titolo.tabIndex = -1;
    const parti: HTMLElement[] = [titolo];
    const dati = this.dati;

    const avvertenza = (dati?.avvertenza ?? "").replace(/^_|_$/g, "").trim();
    if (avvertenza) parti.push(sezione("Con chi parli", testo(avvertenza)));

    const modelli = (dati?.modelli ?? []).filter((m) => m.fornitore || m.paese);
    if (modelli.length) {
      const elenco = el("ul", "kb-info-modelli");
      const separati = (dati?.modelli ?? []).some((m) => m.uso === "wiki");
      for (const m of modelli) elenco.append(voceModello(m, separati));
      parti.push(sezione("Dove girano i modelli", elenco));
    }

    const info = dati?.informazioni;
    if (info?.privacy || info?.privacy_link) {
      const corpo: HTMLElement[] = [];
      if (info.privacy) corpo.push(testo(info.privacy));
      if (info.privacy_link) {
        const a = el("a", "kb-info-completa");
        a.href = info.privacy_link;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = "Leggi l'informativa completa";
        a.append(text("span", "kb-solo-lettori", " (si apre in una nuova scheda)"));
        corpo.push(el("p"));
        corpo[corpo.length - 1].append(a);
      }
      parti.push(sezione("La privacy", ...corpo));
    }

    if (info?.altro) parti.push(sezione("Da sapere anche", testo(info.altro)));

    if (parti.length === 1) {
      parti.push(testo("Le informazioni non sono arrivate dal servizio. Riprova fra poco."));
    }

    const torna = el("button", "kb-info-torna");
    torna.type = "button";
    torna.textContent = "Torna alla conversazione";
    torna.addEventListener("click", () => this.chiudiInfo(true));
    parti.push(torna);
    return parti;
  }

  // ---------- telefono ----------

  private scorrimentoDelSito = "";
  private seguiTastiera = () => this.adattaAllaTastiera();

  /**
   * Sul telefono il pannello occupa lo schermo: un pannello flottante lascia
   * tre righe sopra la tastiera. La pagina sotto non scorre finche' e'
   * aperto, e il pannello segue l'area visibile quando la tastiera la
   * restringe.
   */
  private schermoIntero(aperto: boolean): void {
    const telefono = window.matchMedia("(max-width: 480px)").matches;
    const vista = window.visualViewport;
    if (aperto && telefono) {
      this.scorrimentoDelSito = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      vista?.addEventListener("resize", this.seguiTastiera);
      vista?.addEventListener("scroll", this.seguiTastiera);
      this.adattaAllaTastiera();
    } else if (!aperto) {
      document.body.style.overflow = this.scorrimentoDelSito;
      vista?.removeEventListener("resize", this.seguiTastiera);
      vista?.removeEventListener("scroll", this.seguiTastiera);
      this.root.style.removeProperty("--kb-altezza");
      this.root.style.removeProperty("--kb-alto");
    }
  }

  private adattaAllaTastiera(): void {
    const vista = window.visualViewport;
    if (!vista) return;
    this.root.style.setProperty("--kb-altezza", `${vista.height}px`);
    this.root.style.setProperty("--kb-alto", `${vista.offsetTop}px`);
    this.scroll();
  }

  // ---------- invio ----------

  private async submit(): Promise<void> {
    const value = this.input.value.trim();
    if (!value || this.busy) return;

    this.input.value = "";
    this.togliDomande();
    this.addMessage("user", value);
    this.history.push({ role: "user", content: value });
    this.setBusy(true);
    this.inizia("Leggo la domanda");

    let answer = "";
    let bubble: HTMLDivElement | null = null;
    let turno = "";
    let modulo: Modulo | null = null;
    this.controller = new AbortController();

    await streamChat(
      this.options.apiUrl,
      this.options.token,
      this.history,
      this.sessionId,
      {
        onMeta: (sessionId, turnId) => {
          turno = turnId;
          this.sessionId = sessionId;
          rememberSessionId(sessionId);
        },
        onToken: (chunk) => {
          answer += chunk;
          if (!bubble) {
            // La risposta e' arrivata, gia' verificata: i passi hanno finito
            // il loro lavoro.
            this.chiudiPassi();
            bubble = this.addMessage("assistant", "");
          }
          render(bubble, answer);
          this.scroll();
        },
        // `label` arriva già pronta dal backend: il widget la mostra com'è,
        // non traduce né interpreta i nomi degli strumenti.
        onToolStart: (_tool, label) => this.inizia(label),
        onToolEnd: () => this.finito(),
        onAttesa: () => this.occupato(),
        onModulo: (m) => { modulo = m; },
        onError: (code, message) => {
          this.showError(message || `Errore: ${code}`);
          this.setBusy(false);
        },
        onDone: () => {
          // La risposta verificata si annuncia intera, una volta sola.
          if (bubble) {
            this.annuncio.textContent = bubble.textContent ?? "";
            if (modulo) this.mostraModulo(bubble, modulo);
            else if (turno) this.chiediSeUtile(bubble, turno);
          }
          this.setBusy(false);
          if (modulo) this.fuocoSulModulo();
        },
      },
      this.controller.signal,
    );

    this.controller = null;
    if (answer) this.history.push({ role: "assistant", content: answer });
    // Rete di sicurezza: se per qualsiasi motivo il turno non si fosse
    // chiuso, l'attesa finisce comunque qui.
    this.setBusy(false);
  }

  // ---------- il modulo di un'azione ----------

  private moduloAperto: HTMLFormElement | null = null;

  /**
   * Il modulo che il modello ha proposto: la persona lo corregge, lo
   * completa e lo manda lei. Finche' non preme «Manda» non parte niente.
   */
  private mostraModulo(bubble: HTMLDivElement, modulo: Modulo): void {
    const form = el("form", "kb-modulo");
    form.noValidate = true; // i messaggi li da' il backend, nella nostra lingua
    form.setAttribute("aria-label", "Il messaggio da mandare");
    const prefisso = `kb-${modulo.token.slice(-8).replace(/[^a-z0-9]/gi, "")}`;
    const controlli = new Map<string, HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>();
    const errori = new Map<string, HTMLSpanElement>();

    for (const campo of modulo.campi) {
      const id = `${prefisso}-${campo.nome}`;
      const riga = el("div", `kb-campo kb-campo-${campo.tipo}`);
      const controllo = this.controllo(campo, id, modulo.valori[campo.nome] ?? "");
      const errore = el("span", "kb-campo-errore");
      errore.id = `${id}-errore`;
      errore.hidden = true;
      controllo.setAttribute("aria-describedby", errore.id);
      const etichetta = el("label");
      etichetta.htmlFor = id;
      etichetta.textContent = campo.etichetta + (campo.obbligatorio && campo.tipo !== "casella" ? " *" : "");
      if (campo.tipo === "casella") {
        etichetta.prepend(controllo);
        riga.appendChild(etichetta);
        if (campo.nome === "consenso" && modulo.informativa) {
          riga.appendChild(text("p", "kb-informativa", modulo.informativa));
        }
      } else {
        riga.append(etichetta, controllo);
      }
      riga.appendChild(errore);
      form.appendChild(riga);
      controlli.set(campo.nome, controllo);
      errori.set(campo.nome, errore);
    }

    if (modulo.testo) form.appendChild(text("p", "kb-modulo-nota", modulo.testo));
    const generale = el("p", "kb-modulo-esito");
    generale.setAttribute("role", "alert");
    generale.hidden = true;
    const azioni = el("div", "kb-modulo-azioni");
    const manda = el("button", "kb-modulo-manda");
    manda.type = "submit";
    manda.textContent = "Manda";
    const annulla = el("button", "kb-modulo-annulla");
    annulla.type = "button";
    annulla.textContent = "Annulla";
    azioni.append(manda, annulla);
    form.append(generale, azioni);

    const chiudi = (messaggio: string) => {
      form.replaceWith(text("div", "kb-modulo-fatto", messaggio));
      this.moduloAperto = null;
      this.annuncio.textContent = messaggio;
      this.scroll();
      this.input.focus();
    };

    annulla.addEventListener("click", () => chiudi("Messaggio annullato: non è partito niente."));

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const valori: Record<string, string | boolean> = {};
      for (const [nome, c] of controlli) {
        valori[nome] = c instanceof HTMLInputElement && c.type === "checkbox" ? c.checked : c.value;
      }
      manda.disabled = true;
      manda.textContent = "Mando…";
      for (const [nome, e] of errori) {
        e.hidden = true;
        controlli.get(nome)?.removeAttribute("aria-invalid");
      }
      generale.hidden = true;
      const esito = await confermaAzione(this.options.apiUrl, this.options.token, this.sessionId, modulo, valori);
      if (esito.ok) {
        chiudi(esito.messaggio);
        return;
      }
      manda.disabled = false;
      manda.textContent = "Manda";
      let primo: HTMLElement | null = null;
      for (const [nome, messaggio] of Object.entries(esito.errori)) {
        const e = errori.get(nome);
        const c = controlli.get(nome);
        if (!e || !c) continue;
        e.textContent = messaggio;
        e.hidden = false;
        c.setAttribute("aria-invalid", "true");
        primo ??= c;
      }
      generale.textContent = esito.messaggio;
      generale.hidden = false;
      if (esito.chiuso) {
        manda.disabled = true;
        annulla.textContent = "Chiudi";
      }
      (primo ?? generale).focus?.();
      this.scroll();
    });

    bubble.after(form);
    this.moduloAperto = form;
    this.scroll();
  }

  private controllo(campo: Campo, id: string, valore: string): HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement {
    let c: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
    if (campo.tipo === "testo_lungo") {
      c = el("textarea", "kb-campo-input");
      c.rows = 5;
    } else if (campo.tipo === "scelta") {
      c = el("select", "kb-campo-input");
      c.appendChild(new Option("Scegli…", ""));
      for (const o of campo.opzioni) c.appendChild(new Option(o, o));
    } else {
      c = el("input", "kb-campo-input");
      c.type = { email: "email", telefono: "tel", casella: "checkbox" }[campo.tipo as string] ?? "text";
      if (campo.tipo === "email") c.autocomplete = "email";
      if (campo.tipo === "telefono") c.autocomplete = "tel";
      if (campo.nome === "nome") c.autocomplete = "name";
    }
    c.id = id;
    c.name = campo.nome;
    if (campo.obbligatorio) c.setAttribute("aria-required", "true");
    if (campo.massimo && !(c instanceof HTMLSelectElement) && campo.tipo !== "casella") {
      (c as HTMLInputElement).maxLength = campo.massimo;
    }
    if (campo.tipo !== "casella") c.value = valore;
    return c;
  }

  /** Il fuoco sul primo campo da riempire: di solito il nome. */
  private fuocoSulModulo(): void {
    const form = this.moduloAperto;
    if (!form) return;
    const vuoto = [...form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
      "input:not([type=checkbox]), textarea",
    )].find((c) => !c.value.trim());
    (vuoto ?? form.querySelector<HTMLElement>(".kb-modulo-manda"))?.focus();
  }

  // ---------- feedback ----------

  /** «Ti è stata utile?» sotto una risposta: un clic, poi «Grazie». */
  private chiediSeUtile(bubble: HTMLDivElement, turno: string): void {
    const riga = el("div", "kb-utile");
    riga.appendChild(text("span", "kb-utile-domanda", "Ti è stata utile?"));
    const scelte: [string, "su" | "giu", string][] = [
      ["👍", "su", "Sì, mi è stata utile"],
      ["👎", "giu", "No, non mi è stata utile"],
    ];
    for (const [segno, valore, etichetta] of scelte) {
      const pulsante = el("button", "kb-pollice");
      pulsante.type = "button";
      pulsante.textContent = segno;
      pulsante.setAttribute("aria-label", etichetta);
      pulsante.addEventListener("click", () => {
        void mandaFeedback(this.options.apiUrl, this.options.token, turno, valore);
        riga.replaceChildren(text("span", "kb-utile-domanda", "Grazie"));
      });
      riga.appendChild(pulsante);
    }
    bubble.after(riga);
    this.scroll();
  }

  // ---------- stato ----------

  private setBusy(busy: boolean): void {
    this.busy = busy;
    this.send.disabled = busy;
    this.input.disabled = busy;
    if (!busy) {
      this.chiudiPassi();
      // Con un modulo aperto il fuoco e' suo: chi scrive deve riempirlo.
      if (!this.moduloAperto) this.input.focus();
    }
    this.scroll();
  }

  // ---------- i passi dell'attesa ----------

  /** Comincia un passo: quello prima, se era ancora aperto, e' fatto. */
  private inizia(etichetta: string): void {
    if (!this.passoInCorso && !this.elencoPassi.childElementCount) {
      this.inizioTurno = Date.now();
      this.passi.hidden = false;
      this.spiegazione.hidden = true;
      this.orologio = window.setInterval(() => this.batti(), 1000);
    }
    this.finito();
    const voce = el("li", "kb-passo kb-passo-in-corso");
    voce.appendChild(el("span", "kb-dot"));
    voce.appendChild(text("span", "kb-passo-testo", etichetta));
    const tempo = el("span", "kb-passo-tempo");
    voce.appendChild(tempo);
    this.elencoPassi.appendChild(voce);
    this.passoInCorso = { voce, tempo, da: Date.now() };
    this.annuncio.textContent = etichetta;
    this.scroll();
  }

  /**
   * Il servizio del modello e' occupato e il backend riprova. Si dice sul
   * passo in corso, e resta anche dopo: spiega il tempo in piu'. Non dice
   * lo stato del servizio: a chi aspetta basta sapere che si riprova.
   */
  private occupato(): void {
    const frase = "il servizio è occupato, riprovo";
    if (!this.passoInCorso) {
      this.inizia(frase.charAt(0).toUpperCase() + frase.slice(1));
      return;
    }
    const { voce } = this.passoInCorso;
    if (!voce.querySelector(".kb-passo-nota")) {
      voce.querySelector(".kb-passo-testo")?.after(text("span", "kb-passo-nota", ` · ${frase}`));
    }
    this.annuncio.textContent = frase;
  }

  /** Il passo in corso e' finito: spunta, e i secondi restano se c'erano. */
  private finito(): void {
    if (!this.passoInCorso) return;
    const { voce } = this.passoInCorso;
    voce.classList.remove("kb-passo-in-corso");
    voce.classList.add("kb-passo-fatto");
    voce.querySelector(".kb-dot")?.replaceWith(text("span", "kb-spunta", "✓"));
    this.passoInCorso = null;
  }

  /** Ogni secondo: i secondi del passo in corso, e la spiegazione dopo 20. */
  private batti(): void {
    const ora = Date.now();
    if (this.passoInCorso) {
      const secondi = Math.floor((ora - this.passoInCorso.da) / 1000);
      // Prima dei 5 secondi un numero che corre mette fretta e non informa.
      this.passoInCorso.tempo.textContent = secondi >= 5 ? ` · ${secondi} s` : "";
    }
    if (this.spiegazione.hidden && ora - this.inizioTurno >= 20000) {
      this.spiegazione.hidden = false;
      this.scroll();
    }
  }

  private chiudiPassi(): void {
    window.clearInterval(this.orologio);
    this.orologio = undefined;
    this.passoInCorso = null;
    this.elencoPassi.replaceChildren();
    this.spiegazione.hidden = true;
    this.passi.hidden = true;
  }

  private addMessage(role: "user" | "assistant", content: string): HTMLDivElement {
    const bubble = el("div", `kb-msg kb-msg-${role}`);
    bubble.textContent = content;
    this.log.appendChild(bubble);
    this.scroll();
    return bubble;
  }

  private showError(message: string): void {
    const box = el("div", "kb-error");
    box.textContent = message;
    this.log.appendChild(box);
    this.scroll();
  }

  private scroll(): void {
    this.log.scrollTop = this.log.scrollHeight;
  }
}

// ---------- utilità ----------

/** Crea un elemento conservandone il tipo: niente cast al chiamante. */
function sezione(titolo: string, ...corpo: HTMLElement[]): HTMLElement {
  const parte = el("section", "kb-info-parte");
  parte.append(text("h3", "kb-info-sotto", titolo), ...corpo);
  return parte;
}

function testo(contenuto: string): HTMLParagraphElement {
  return text("p", "kb-info-testo", contenuto);
}

/** A cosa serve un modello, detto a chi non sa cos'e' la wiki. */
function voceModello(m: DoveGira, separati: boolean): HTMLLIElement {
  const uso =
    m.uso === "wiki"
      ? "Prepara le pagine da cui l'assistente risponde, e rilegge alcune conversazioni per controllare le risposte"
      : separati
        ? "Risponde alle domande"
        : "Risponde alle domande, prepara le pagine da cui risponde, e rilegge alcune conversazioni per controllare le risposte";
  const voce = el("li");
  voce.append(text("span", "kb-info-uso", uso));
  if (m.fornitore) voce.append(text("span", "kb-info-dato", `Chi lo fa girare: ${m.fornitore}`));
  if (m.paese) voce.append(text("span", "kb-info-dato", `Dove: ${m.paese}`));
  return voce;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className = "",
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  return node;
}

function text<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  content: string,
): HTMLElementTagNameMap[K] {
  const node = el(tag, className);
  node.textContent = content;
  return node;
}

const SESSION_KEY = "kb-session";

/**
 * L'identificativo di sessione vive quanto la scheda aperta: ricuce i turni di
 * una conversazione, non riconosce la persona fra una visita e l'altra.
 * `sessionStorage` può lanciare in navigazione privata o con i dati di sito
 * bloccati, quindi ogni accesso è protetto.
 */
function readSessionId(): string {
  try {
    const existing = sessionStorage.getItem(SESSION_KEY);
    if (existing) return existing;
  } catch {
    /* niente memoria disponibile: si procede con un id volatile */
  }
  const fresh = newId();
  rememberSessionId(fresh);
  return fresh;
}

function rememberSessionId(value: string): void {
  try {
    sessionStorage.setItem(SESSION_KEY, value);
  } catch {
    /* ignorato di proposito */
  }
}

function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID().replace(/-/g, "");
  }
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}
