import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Only real API prefixes are proxied. "/finance" stays a client-side route,
// because the finance API lives under "/api/finance".
const apiPaths = ["/api", "/chat", "/conversations", "/health"];

// KAIROS_API_PROXY points the dev server at a second backend, for trying a
// branch without stopping the one already running on :8000.
const apiTarget = process.env.KAIROS_API_PROXY ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  test: { environment: "jsdom" },
  server: {
    port: 5173,
    proxy: Object.fromEntries(
      apiPaths.map((path) => [
        path,
        { target: apiTarget, changeOrigin: true },
      ]),
    ),
  },
});
