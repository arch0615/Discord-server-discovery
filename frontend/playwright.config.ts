import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end configuration.
 *
 * These run against a real stack — a real database, the real API, the real
 * build — because that is the only thing the component tests cannot cover: the
 * seams between them. Nothing here is mocked.
 *
 * Point E2E_BASE_URL at a running deployment, or leave it unset and Playwright
 * will build and start the frontend itself. The API and database must already
 * be running either way; standing up Postgres from a test runner would make a
 * failure ambiguous between the app and the fixture.
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./e2e",
  // A workflow test asserts on shared state — a run started, a community
  // reviewed — so two of them in parallel would interfere.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI ? [["github"], ["list"]] : [["list"]],
  use: {
    baseURL,
    // Kept only for a failure: a trace per passing test is gigabytes of noise.
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : {
        command: "npm run build && npm run start",
        url: baseURL,
        reuseExistingServer: !process.env.CI,
        timeout: 180_000,
      },
});
