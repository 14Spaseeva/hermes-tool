import path from "path"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// The build goes into hermes/ui/static/, which the Python package ships (ADR 0011):
// installing or running hermes needs no Node.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  build: {
    outDir: "../static",
    emptyOutDir: true,
  },
  server: {
    // `npm run dev` talks to a running `hermes ui --port 8765`.
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
})
