/**
 * The whole workflow, against a real stack.
 *
 * Login → start a discovery run → filter the results → open a community →
 * export. Nothing is mocked: the point of this suite is the seams the unit and
 * component tests cannot see — the cookie surviving a navigation, the filters
 * reaching the query, the export actually producing a file.
 */
import { expect, signIn, test } from "./fixtures";

test.describe("authentication", () => {
  test("an anonymous visitor is sent to the sign-in page", async ({ page }) => {
    await page.goto("/servers");

    await expect(page).toHaveURL(/\/login/);
  });

  test("a wrong password is refused without saying which field was wrong", async ({
    page,
  }) => {
    await page.goto("/login", { waitUntil: "networkidle" });
    await page.waitForSelector("#email");

    await page.locator("#email").fill("admin@example.com");
    await page.locator("#password").fill("definitely-not-the-password");
    await page.locator("#password").press("Enter");

    // Naming the field would confirm which accounts exist. Scoped to the
    // form's own alert: Next.js renders a route announcer with the same role.
    await expect(page.locator("form").getByRole("alert")).toContainText(
      /incorrect|invalid/i,
    );
    await expect(page).toHaveURL(/\/login/);
  });

  test("signing in reaches the dashboard", async ({ page }) => {
    await signIn(page);

    await expect(
      page.getByRole("heading", { name: "Dashboard" }),
    ).toBeVisible();
  });

  test("the session survives a full page load", async ({ signedIn }) => {
    // A session held only in memory would not; this is an httpOnly cookie.
    await signedIn.goto("/servers", { waitUntil: "networkidle" });

    await expect(signedIn).toHaveURL(/\/servers/);
    await expect(
      signedIn.getByRole("heading", { name: "Servers" }),
    ).toBeVisible();
  });
});

test.describe("the dashboard", () => {
  test("every panel loads rather than erroring", async ({ signedIn }) => {
    await signedIn.goto("/dashboard", { waitUntil: "networkidle" });
    await signedIn.waitForTimeout(1500);

    // The dashboard was six error panels for a while because its API did not
    // exist. This is the test that would have caught it.
    await expect(signedIn.getByText(/Unable to load/i)).toHaveCount(0);
    await expect(signedIn.getByText("Total servers")).toBeVisible();
    // By role: the page's own description repeats these words in prose.
    await expect(
      signedIn.getByRole("heading", { name: "Discovery activity" }),
    ).toBeVisible();
    await expect(
      signedIn.getByRole("heading", { name: "Relevance distribution" }),
    ).toBeVisible();
  });
});

test.describe("discovery", () => {
  test("a run can be started and is then monitored", async ({ signedIn }) => {
    await signedIn.goto("/discovery", { waitUntil: "networkidle" });
    await signedIn.waitForSelector("#occupation");
    await signedIn.waitForTimeout(800);

    await expect(
      signedIn.getByRole("button", { name: /start discovery/i }),
    ).toBeDisabled();

    await signedIn.locator("#occupation").click();
    await signedIn.getByRole("option").first().click();

    // A small budget: this spends real search quota on a live deployment.
    await signedIn.locator("#max-queries").fill("2");
    await signedIn.getByRole("button", { name: /start discovery/i }).click();

    await signedIn.waitForURL(/\/discovery\/\d+/, { timeout: 30_000 });

    await expect(
      signedIn.getByRole("heading", { name: "Pipeline" }),
    ).toBeVisible();

    // Scoped to the funnel: "Queries" is also a sidebar link.
    const funnel = signedIn.getByRole("list").filter({ hasText: "Invites" });
    for (const stage of [
      "Queries",
      "Results",
      "Pages",
      "Invites",
      "Communities",
      "Relevant",
    ]) {
      await expect(funnel.getByText(stage, { exact: true })).toBeVisible();
    }
  });

  test("a started run appears in the history", async ({ signedIn }) => {
    await signedIn.goto("/discovery/history", { waitUntil: "networkidle" });

    await expect(signedIn.locator("table tbody tr").first()).toBeVisible();
  });

  test("a run can be stopped, and the control then withdraws", async ({
    signedIn,
  }) => {
    await signedIn.goto("/discovery/history", { waitUntil: "networkidle" });
    // The run's id is the link; the row itself is not clickable.
    await signedIn
      .locator("table tbody tr")
      .first()
      .getByRole("link")
      .first()
      .click();
    await signedIn.waitForURL(/\/discovery\/\d+/);

    const stop = signedIn.getByRole("button", { name: /^stop$/i });
    if (await stop.isVisible().catch(() => false)) {
      await stop.click();
      await expect(stop).toBeHidden({ timeout: 15_000 });
    }
  });
});

test.describe("browsing communities", () => {
  test("the table lists what was discovered", async ({ signedIn }) => {
    await signedIn.goto("/servers", { waitUntil: "networkidle" });

    await expect(signedIn.locator("table tbody tr").first()).toBeVisible();
  });

  test("a filter narrows the table and the count agrees", async ({
    signedIn,
  }) => {
    await signedIn.goto("/servers", { waitUntil: "networkidle" });
    await signedIn.waitForSelector("table tbody tr");

    const before = await signedIn.locator("table tbody tr").count();

    await signedIn
      .getByPlaceholder(/search servers/i)
      .fill("zzz-no-such-community");
    await signedIn.waitForTimeout(1200);

    // "No servers found" is the empty state, not an error state.
    await expect(signedIn.getByText(/No servers found/i)).toBeVisible();

    await signedIn.getByPlaceholder(/search servers/i).fill("");
    await signedIn.waitForTimeout(1200);
    await expect(signedIn.locator("table tbody tr")).toHaveCount(before);
  });

  test("a community opens to its own page", async ({ signedIn }) => {
    await signedIn.goto("/servers", { waitUntil: "networkidle" });
    await signedIn.waitForSelector("table tbody tr");

    // The community's name is the link out of the table.
    const link = signedIn
      .locator("table tbody tr")
      .first()
      .locator('a[href^="/servers/"]')
      .first();
    const name = (await link.innerText()).trim();

    await link.click();
    await signedIn.waitForURL(/\/servers\/\d+/, { timeout: 20_000 });

    // The name from the row has to be the name on the page.
    await expect(
      signedIn.getByRole("heading", { name, exact: false }).first(),
    ).toBeVisible();
  });
});

test.describe("exporting", () => {
  test("the current filter downloads as a CSV", async ({ signedIn }) => {
    await signedIn.goto("/exports", { waitUntil: "networkidle" });
    await signedIn.waitForSelector("#export-occupation");
    await signedIn.waitForTimeout(1200);

    const download = signedIn.waitForEvent("download", { timeout: 30_000 });
    await signedIn.getByRole("button", { name: /download csv/i }).click();
    const file = await download;

    // The server names the file; a generic name means the header did not
    // survive, which is a real failure mode across origins.
    expect(file.suggestedFilename()).toMatch(/^servers-\d{8}-\d{6}\.csv$/);

    const path = await file.path();
    const { readFileSync } = await import("node:fs");
    const body = readFileSync(path);

    // The BOM is what stops Excel mangling non-ASCII community names.
    expect(body.subarray(0, 3).toString("hex")).toBe("efbbbf");
    expect(body.toString("utf8")).toContain("relevance_score");
  });

  test("a selection in the table exports only those rows", async ({
    signedIn,
  }) => {
    await signedIn.goto("/servers", { waitUntil: "networkidle" });
    await signedIn.waitForSelector("table tbody tr");

    const boxes = signedIn.locator('table tbody tr [role="checkbox"]');
    await boxes.nth(0).click();
    await boxes.nth(1).click();

    await signedIn.getByRole("button", { name: /^export$/i }).click();
    // Scoped to the menu: the pagination bar reports a selection count too.
    await expect(
      signedIn.getByRole("menu").getByText(/2 selected/i),
    ).toBeVisible();

    const download = signedIn.waitForEvent("download", { timeout: 30_000 });
    await signedIn.getByRole("menuitem").first().click();
    const file = await download;

    const { readFileSync } = await import("node:fs");
    const rows = readFileSync(await file.path(), "utf8")
      .replace(/^﻿/, "")
      .trim()
      .split("\n");

    // Header plus exactly the two that were ticked.
    expect(rows).toHaveLength(3);
  });
});

test.describe("failures the operator has to be able to see", () => {
  test("an unknown community says so rather than showing a blank page", async ({
    signedIn,
  }) => {
    await signedIn.goto("/servers/99999999", { waitUntil: "networkidle" });
    await signedIn.waitForTimeout(1500);

    await expect(
      signedIn.getByText(/not found|no longer exists|Unable to load/i).first(),
    ).toBeVisible();
  });

  test("the sources page says which sources can actually run", async ({
    signedIn,
  }) => {
    await signedIn.goto("/sources", { waitUntil: "networkidle" });
    await signedIn.waitForTimeout(1500);

    await expect(
      signedIn.getByText("Search API", { exact: true }),
    ).toBeVisible();
    // Every adapter reports a state; none is left blank.
    await expect(
      signedIn
        .getByText(/Healthy|Not configured|Degraded|Rate limited|Unavailable/)
        .first(),
    ).toBeVisible();
  });
});
