import { defineConfig, devices } from "@playwright/test";

import { API_PORT, BACKEND_DIR, BACKEND_ENV, ENGINE_PORT, WEB_PORT, uvBin } from "./e2e/env";

// The flows build on each other (one chain), so tests run in order on a single worker: the
// exchange (M7.5) trades the lot the lifecycle creates; the terminal (M8.6) adds a bot to it.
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
  projects: [
    { name: "lifecycle", testMatch: /lifecycle\.spec\.ts/ },
    { name: "exchange", testMatch: /exchange\.spec\.ts/, dependencies: ["lifecycle"] },
    // M8.6: the terminal with a real market maker bot, on the exchange's chain.
    { name: "terminal", testMatch: /terminal\.spec\.ts/, dependencies: ["exchange"] },
    // M11.3: a hybrid season with a service fee paid by one beneficiary and forfeited by the other.
    { name: "agreements", testMatch: /agreements\.spec\.ts/, dependencies: ["terminal"] },
  ],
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
      env: {
        CITRUS_WEB_PORT: String(WEB_PORT),
        CITRUS_API_TARGET: `http://127.0.0.1:${API_PORT}`,
        CITRUS_ENGINE_WS_TARGET: `ws://127.0.0.1:${ENGINE_PORT}`,
      },
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
