import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";

const ENGINE_URL = process.env.ENGINE_URL ?? "http://127.0.0.1:8800";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
      "@fixtures": path.resolve(__dirname, "../fixtures"),
    },
  },
  server: {
    port: 5173,
    fs: {
      allow: [path.resolve(__dirname, "..")],
    },
    // Practice-live / Final-live: the Python engine (python3 -m engine.api <dataset> --port 8800)
    // serves both the UI contract (/engine/*) and raw documents (/api/documents/{id}/raw).
    proxy: {
      "/engine": { target: ENGINE_URL, changeOrigin: false },
      "/api": { target: ENGINE_URL, changeOrigin: false },
    },
  },
});
