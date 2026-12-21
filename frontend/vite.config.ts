import { defineConfig } from "vite";
import type { Plugin } from "vite";
import react from "@vitejs/plugin-react";

/**
 * The production CSP in index.html is strict (`script-src 'self'`). During
 * `vite` dev, @vitejs/plugin-react injects an inline react-refresh preamble, so
 * only the dev server relaxes script-src. The built app keeps the strict meta.
 */
function devCsp(command: "build" | "serve"): Plugin {
  return {
    name: "dir-ai-dev-csp",
    transformIndexHtml(html) {
      if (command !== "serve") {
        return html;
      }
      return html.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'");
    },
  };
}

export default defineConfig(({ command }) => ({
  base: "./",
  plugins: [react(), devCsp(command)],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
}));
