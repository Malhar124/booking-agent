import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// The built page on recorded prices, so the run is offline and repeatable. PYTHON: another
// interpreter, such as the one with the versions that Vercel gets.
const python = process.env.PYTHON ?? "uv run python";
const url = "http://127.0.0.1:5175";

export default defineConfig({
  testDir: "e2e",
  use: { baseURL: url, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: {
    command: `${python} -m bench.goals.serve 5175`,
    cwd: path.resolve(import.meta.dirname, ".."),
    url: `${url}/healthz`,
  },
});
