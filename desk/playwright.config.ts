import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// The built page on recorded prices, so the run is offline and repeatable. PYTHON: another
// interpreter, such as the one with the versions that Vercel gets.
const python = process.env.PYTHON ?? "uv run python";
const url = "http://127.0.0.1:5175";
const server = (port: number, more = "") => ({
  command: `${python} -m bench.goals.serve ${port} ${more}`,
  cwd: path.resolve(import.meta.dirname, ".."),
  url: `http://127.0.0.1:${port}/healthz`,
});

export default defineConfig({
  testDir: "e2e",
  use: { baseURL: url, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [server(5175), server(5176, "google")], // the second one has accounts (login.spec.ts)
});
