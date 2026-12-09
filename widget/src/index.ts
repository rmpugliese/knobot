/**
 * Punto d'ingresso del widget.
 *
 * Compilato in un unico bundle IIFE che espone `window.Knobot`: il sito
 * ospite lo include con un solo <script>, senza build step e senza dipendenze
 * globali.
 */
import { ChatWidget, type WidgetOptions } from "./ui";

// Va letto subito: `document.currentScript` vale solo mentre lo script viene
// eseguito, e dopo torna null.
const scriptTag = document.currentScript as HTMLScriptElement | null;

let instance: ChatWidget | null = null;

export function init(options: WidgetOptions): ChatWidget {
  if (!options.apiUrl) throw new Error("Knobot.init: apiUrl mancante");
  if (!options.token) throw new Error("Knobot.init: token mancante");
  if (instance) instance.ricolloca(options.container);
  else instance = new ChatWidget(options);
  return instance;
}

export function open(): void {
  instance?.open();
}

function autoInit(): void {
  if (!scriptTag) return;
  const data = scriptTag.dataset;
  if (!data.token || !data.apiUrl) return;
  const start = () =>
    init({
      apiUrl: data.apiUrl as string,
      token: data.token as string,
      title: data.title,
      subtitle: data.subtitle,
      greeting: data.greeting,
      launcher: data.launcher,
      shape: data.shape,
      color: data.color,
      colorText: data.colorText,
      container: data.container,
    });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
}

autoInit();
