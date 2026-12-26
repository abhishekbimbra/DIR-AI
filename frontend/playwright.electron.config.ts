import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests-electron",
  fullyParallel: false,
  workers: 1,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  forbidOnly: Boolean(process.env.CI),
  retries: 0,
  reporter: "list",
  use: {
    trace: "retain-on-failure",
  },
});
