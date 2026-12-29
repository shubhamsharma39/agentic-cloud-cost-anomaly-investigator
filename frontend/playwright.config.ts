import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests against the production build and a real API with a fresh database.
 * Run `npm run build` first, with the Python environment active. Neither port is one the app normally uses.
 */
const API = `http://127.0.0.1:${process.env.TEST_API_PORT ?? 8123}`;
const DASHBOARD = `http://localhost:${process.env.TEST_DASHBOARD_PORT ?? 3123}`;
const CI = Boolean(process.env.CI);

// Workers load this file too, and only the main process starts the servers.
const database = process.env.TEST_WORKER_INDEX ? "" : join(mkdtempSync(join(tmpdir(), "payment-ops-")), "browser.db");

export default defineConfig({
  testDir: "e2e",
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  workers: 2,
  expect: { timeout: 15_000 },
  reporter: CI ? [["github"], ["list"], ["html", { open: "never" }]] : "list",
  use: { baseURL: DASHBOARD, trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"], contextOptions: { reducedMotion: "reduce" } } },
  ],
  webServer: [
    {
      command: `python -m uvicorn backend.main:app --port ${new URL(API).port}`,
      cwd: "..",
      url: `${API}/health`,
      // Blank values win over a local .env, so the tests never call Gemini or a shared service.
      env: {
        DATABASE_URL: `sqlite+aiosqlite:///${database.replaceAll("\\", "/")}`,
        GEMINI_API_KEY: "",
        OIDC_ISSUER: "",
        DEMO_ACCOUNTS: "true",
        REDIS_URL: "",
        KAFKA_BOOTSTRAP_SERVERS: "",
        OTEL_EXPORTER_OTLP_ENDPOINT: "",
      },
    },
    { command: `npx next start --port ${new URL(DASHBOARD).port}`, url: `${DASHBOARD}/icon.svg`, env: { BACKEND_URL: API } },
  ],
});
