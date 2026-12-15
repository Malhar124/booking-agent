import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const agent = "http://127.0.0.1:8003";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Same origin in dev: no CORS.
  server: { port: 5174, strictPort: true, proxy: { "/v1/agent": agent, "/healthz": agent } },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
