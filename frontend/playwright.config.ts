import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  timeout: 45_000,
  use: {
    baseURL: process.env.SF_TEST_ORIGIN || "http://127.0.0.1:18020",
    ...(process.env.SF_BROWSER_PATH ? { launchOptions: { executablePath: process.env.SF_BROWSER_PATH } } : {}),
  },
});
