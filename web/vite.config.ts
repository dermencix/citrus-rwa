import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The E2E stack runs on its own ports (web 5174 -> API 8001) next to the dev stack.
const port = Number(process.env.CITRUS_WEB_PORT ?? 5173);
const apiTarget = process.env.CITRUS_API_TARGET ?? "http://127.0.0.1:8000";
const engineWsTarget = process.env.CITRUS_ENGINE_WS_TARGET ?? "ws://127.0.0.1:8100";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port,
    strictPort: true, // SIWE domain/uri are configured for this exact host:port
    proxy: {
      // Same origin for the API keeps the SIWE session cookie simple (no CORS credentials).
      "/api": {
        target: apiTarget,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
      // The matching engine's live book (M7.5); the engine itself listens on loopback only.
      "/engine-ws": {
        target: engineWsTarget,
        ws: true,
        rewrite: (path) => path.replace(/^\/engine-ws/, "/ws"),
      },
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
