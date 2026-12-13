import { expect, test, type Browser, type Page } from "@playwright/test";

async function onboard(browser: Browser, email: string, org: string, brand: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
  await page.getByLabel("Company name").fill(org);
  await page.getByLabel("First brand").fill(brand);
  await page.getByRole("button", { name: "Create organization" }).click();
  await page.waitForURL("**/home");
  return page;
}

test("two organizations onboard through the UI and stay isolated", async ({ browser }) => {
  const run = Date.now();
  const a = await onboard(browser, `owner-a-${run}@example.test`, `Acme ${run}`, "Acme Flights");
  await expect(a.getByRole("heading", { name: "Home" })).toBeVisible();
  await expect(a.getByText("5 setup steps remain")).toBeVisible();
  await expect(a.getByText("Acme Flights")).toBeVisible();

  await a.getByRole("link", { name: "Team" }).click();
  await expect(a.getByRole("cell", { name: `owner-a-${run}@example.test` })).toBeVisible();

  await a.getByRole("link", { name: "Audit log" }).click();
  await expect(a.getByText("organization.created")).toBeVisible();
  await a.getByRole("link", { name: "Verify chain" }).click();
  await expect(a.getByText(/Chain intact: \d+ events checked/)).toBeVisible();

  const b = await onboard(browser, `owner-b-${run}@example.test`, `Beta ${run}`, "Beta");
  const response = await b.goto(a.url());
  expect(response?.status()).toBe(404);
  await expect(b.getByText("This page does not exist, or you do not have access to it.")).toBeVisible();
  await b.goto("/o");
  await expect(b.getByRole("link", { name: `Acme ${run}` })).toHaveCount(0);
  await expect(b.getByRole("link", { name: `Beta ${run}` })).toBeVisible();
});

test("signing out ends the session", async ({ browser }) => {
  const page = await onboard(browser, `owner-c-${Date.now()}@example.test`, "Gamma", "Gamma");
  const home = page.url();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL("http://localhost:3000/");
  await page.goto(home);
  await expect(page).toHaveURL(/\/auth\/dev\?returnTo=/);
});

test("pages send security headers", async ({ request }) => {
  const response = await request.get("/");
  expect(response.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(response.headers()["x-frame-options"]).toBe("DENY");
});
