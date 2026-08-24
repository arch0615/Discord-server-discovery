import { expect, test as base, type Page } from "@playwright/test";

/**
 * Shared setup for the end-to-end suite.
 *
 * Credentials come from the environment so the suite can be pointed at any
 * deployment. The defaults match scripts/seed.py, which is what a developer
 * has locally.
 */
export const CREDENTIALS = {
  email: process.env.E2E_EMAIL ?? "admin@example.com",
  password: process.env.E2E_PASSWORD ?? "correct-horse-battery-staple",
};

/**
 * Signs in through the real form.
 *
 * Not by setting a cookie directly: the login form and the session it
 * establishes are part of what these tests exist to check, and a shortcut here
 * would mean the one path every user takes is the one path never exercised.
 */
export async function signIn(page: Page): Promise<void> {
  await page.goto("/login", { waitUntil: "networkidle" });

  // The form is client-rendered behind a Suspense boundary, so it appears
  // after hydration rather than in the server's HTML.
  await page.waitForSelector("#email", { timeout: 20_000 });

  await page.locator("#email").fill(CREDENTIALS.email);
  await page.locator("#password").fill(CREDENTIALS.password);
  await page.locator("#password").press("Enter");

  await page.waitForURL("**/dashboard", { timeout: 20_000 });
}

export const test = base.extend<{ signedIn: Page }>({
  signedIn: async ({ page }, use) => {
    await signIn(page);
    await use(page);
  },
});

export { expect };
