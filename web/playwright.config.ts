import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// The whole stack on fake backends and a fresh database, so the run is offline and repeatable.
const root = path.resolve(import.meta.dirname, "..");
const data = mkdtempSync(path.join(tmpdir(), "schemagate-e2e-"));
const env = {
  INFERENCE_BACKEND: "fake",
  EMBED_MODEL: "fake",
  CLOUD_MODE: "canned",
  DB_PATH: path.join(data, "e2e.db"),
  INDEX_DIR: path.join(data, "index"),
  BENCH_DIR: data,
};
const service = (module: string, port: number) => ({
  command: `uv run uvicorn ${module}:app --port ${port}`,
  cwd: root,
  url: `http://127.0.0.1:${port}/healthz`,
  env,
  timeout: 120_000,
});

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  use: { baseURL: "http://127.0.0.1:5173", trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    service("gateway.worker.server", 8002),
    service("gateway.mock_cloud.server", 8001),
    service("gateway.api.main", 8000),
    { command: "pnpm dev --host 127.0.0.1", url: "http://127.0.0.1:5173", timeout: 120_000 },
  ],
});
