import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const gateway = "http://127.0.0.1:8000";
const agent = "http://127.0.0.1:8003";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "src") } },
  // Same origin in dev: no CORS. /v1/agent must come before /v1 (first match wins).
  server: { port: 5173, strictPort: true, proxy: { "/v1/agent": agent, "/v1": gateway, "/healthz": gateway } },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
