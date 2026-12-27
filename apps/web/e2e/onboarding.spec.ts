import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("two organizations onboard through the UI and stay isolated", async ({ browser }) => {
  const run = Date.now();
  const a = await onboard(browser, `owner-a-${run}@example.test`, `Acme ${run}`, "Acme Flights");
  await expect(a.getByRole("heading", { name: "Home" })).toBeVisible();
  await expect(a.getByText("6 short setup steps, then your AI team can start planning for you.")).toBeVisible();
  await expect(a.getByText("Acme Flights")).toBeVisible();

  await openPage(a, "Team");
  await expect(a.getByRole("cell", { name: `owner-a-${run}@example.test` })).toBeVisible();

  await openPage(a, "Activity history");
  await expect(a.getByText("Business created", { exact: true })).toBeVisible();
  await a.getByRole("link", { name: "Check nothing was altered" }).click();
  await expect(a.getByText(/Nothing was altered: \d+ entries checked/)).toBeVisible();

  const b = await onboard(browser, `owner-b-${run}@example.test`, `Beta ${run}`, "Beta");
  const response = await b.goto(a.url());
  expect(response?.status()).toBe(404);
  // Signed in only to another business: it says so and offers another sign-in, naming nothing of Acme (t4-2).
  await expect(b.getByText(`owner-b-${run}@example.test is not in this business`)).toBeVisible();
  await expect(b.getByText(`Acme ${run}`)).toHaveCount(0);
  await b.goto("/o");
  await expect(b.getByRole("link", { name: `Acme ${run}` })).toHaveCount(0);
  await expect(b.getByRole("link", { name: `Beta ${run}` })).toBeVisible();
});

test("signing out ends the session", async ({ browser }) => {
  const page = await onboard(browser, `owner-c-${Date.now()}@example.test`, "Gamma", "Gamma");
  const home = page.url();
  await page.getByRole("button", { name: "Your account" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL("http://localhost:3000/");
  await page.goto(home);
  await expect(page).toHaveURL(/\/auth\/dev\?returnTo=/);
});

test("pages send security headers", async ({ request }) => {
  const response = await request.get("/");
  expect(response.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(response.headers()["x-frame-options"]).toBe("DENY");
  // Browsers may upload only to the configured object-storage origin.
  expect(response.headers()["content-security-policy"]).toContain("connect-src 'self' http://localhost:9000");
});
