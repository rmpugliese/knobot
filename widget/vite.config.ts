import { defineConfig } from "vite";

// Bundle unico IIFE: il sito ospite lo include con un solo <script>, senza
// build step lato WordPress e senza dipendenze globali.
export default defineConfig({
  build: {
    lib: {
      entry: "src/index.ts",
      name: "Knobot",
      formats: ["iife"],
      fileName: () => "knobot.js",
    },
    emptyOutDir: true,
  },
});
