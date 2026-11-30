import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: http://localhost:5173 with the API proxied to the backend on :8000.
// Build: served by the backend itself at http://localhost:8000/ui/
// Three pages: index.html (PAYOTO Business, /ui/), nexus.html (PAYOTO Nexus, /nexus) and
// start.html (the chooser at /). The backend serves the last two at their short paths.
export default defineConfig(({ command }) => ({
  base: command === "build" ? "/ui/" : "/",
  plugins: [react()],
  build: {
    rollupOptions: {
      input: {
        index: resolve(import.meta.dirname, "index.html"),
        nexus: resolve(import.meta.dirname, "nexus.html"),
        start: resolve(import.meta.dirname, "start.html"),
      },
    },
  },
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000", "/health": "http://localhost:8000" },
  },
}));
