import { defineConfig, devices } from "@playwright/test";

import { API_PORT, BACKEND_DIR, BACKEND_ENV, WEB_PORT, uvBin } from "./e2e/env";

// The flows build on each other (one chain), so tests run in order on a single worker.
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command: `"${uvBin()}" run citrus api --port ${API_PORT}`,
      cwd: BACKEND_DIR,
      env: BACKEND_ENV,
      url: `http://127.0.0.1:${API_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npx vite",
      env: { CITRUS_WEB_PORT: String(WEB_PORT), CITRUS_API_TARGET: `http://127.0.0.1:${API_PORT}` },
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
