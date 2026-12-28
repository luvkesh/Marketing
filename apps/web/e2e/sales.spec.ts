import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("sales: sample orders stay apart from real sales, and a key is shown once", async ({ browser }) => {
  // A long spec: setup, 90 days of sample orders, four page loads and a second-factor round
  // trip. It takes about 13 s alone and 35 s on a busy machine, and on a loaded CI runner it
  // ran out of the default 60 s at whichever step it had reached (four branches, 2026-12-20).
  test.setTimeout(120_000);
  const page = await onboard(browser, `sales-${Date.now()}@example.test`, "Fare Finders", "Main");
  await openPage(page, "Sales");
  await expect(page.getByRole("heading", { name: "Sales", exact: true })).toBeVisible();
  await expect(page.getByText("No orders yet")).toBeVisible();

  const sample = page.getByRole("region", { name: "Sample orders" });
  await sample.getByRole("button", { name: "Add sample orders" }).click();
  // 90 days of orders, each written once by its id: this takes some seconds.
  await expect(sample.getByText(/^Added \d+ sample orders and \d+ sample leads\.$/)).toBeVisible({ timeout: 30_000 });
  // Real sales are still empty: sample orders are never added to them.
  await expect(page.getByText("No orders yet")).toBeVisible();
  // The page refreshes itself after the sample orders are added; a click that lands during
  // that refresh is dropped (CI showed the live page still open), so click until it opens.
  // Each click gets 15 s before the next one. A second click on the link starts the page load
  // over, so when the sample page took longer than the 3 s this used to wait (a busy CI runner,
  // 2026-12-21 and 2026-12-22), clicking again every 3 s kept it from ever opening.
  await expect(async () => {
    await page.getByRole("link", { name: "Show sample sales" }).click();
    await expect(page).toHaveURL(/data=demo/, { timeout: 15_000 });
  }).toPass();
  const totals = page.getByRole("region", { name: "Last 30 days" });
  await expect(totals.getByText("Demo data")).toBeVisible();
  await expect(totals.getByTestId("sales-totals")).toContainText(/₹[\d,]+\.\d\d from \d+ orders/);
  // Sample orders carry visits, so the last visit gets the credit; ads' own counts are listed apart.
  const sources = page.getByRole("region", { name: "Where sales came from" });
  await expect(sources.getByTestId("sales-coverage")).toContainText(/\d+ of \d+ orders .* have a visit we can trace/);
  await expect(sources.getByTestId("sales-sources")).toContainText("credited, from");
  await sources.getByRole("link", { name: "Shared equally" }).click();
  // The link's own words are in the region already: wait for the new view itself, or the next
  // press lands while the page is still changing and its answer is thrown away with it.
  await page.waitForURL(/[?&]model=/);
  await expect(page.getByRole("region", { name: "Where sales came from" }).getByText("Shared equally")).toBeVisible();

  const keys = page.getByRole("region", { name: "Send orders from your systems" });
  await keys.getByRole("button", { name: "Make a key" }).click();
  // Make a key goes straight on to the second factor, and makes the key on the way back.
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/sales/);
  const region = page.getByRole("region", { name: "Send orders from your systems" });
  // On a busy CI runner the button was still "Saving…" after the default 15 s (PR 447 notes);
  // six copies at once on four cores take about 2 s here. A key that is never made still fails.
  await expect(region.getByText("Key made.")).toBeVisible({ timeout: 60_000 });
  await expect(region.getByText("Copy it now: it is not shown again.", { exact: false })).toBeVisible();
  await expect(region.getByTestId("ingestion-keys").getByText("In use")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Copy it now", { exact: false })).toHaveCount(0);
});

// The way back took more than 20 s on a busy CI runner (PR 615, 2026-12-28) and the save was
// dropped without a word: no key, no message. Here the page's scripts take 22 s. The developer
// sign-in comes back inside the same document; the live sign-in loads the page afresh.
for (const way of ["inside the same document", "as a new document"] as const) {
  test(`sales: a key is made after the second factor on a slow page that comes ${way}`, async ({ browser }) => {
    test.setTimeout(150_000);
    const page = await onboard(browser, `sales-slow-${way.length}-${Date.now()}@example.test`, "Slow Fares", "Main");
    await openPage(page, "Sales");
    const sales = page.url();
    const region = page.getByRole("region", { name: "Send orders from your systems" });
    await region.getByRole("button", { name: "Make a key" }).click();
    await expect(page.getByLabel("Authentication code")).toBeVisible();
    const slow = () =>
      page.route("**/_next/static/**/*.js*", async (route) => {
        await new Promise((done) => setTimeout(done, 22_000));
        await route.continue();
      });
    if (way === "inside the same document") {
      await page.getByLabel("Authentication code").fill("246810");
      await slow();
      await page.getByRole("button", { name: "Confirm" }).click();
      await page.waitForURL(/\/sales/, { timeout: 60_000 });
    } else {
      // The code is confirmed in a second tab that goes elsewhere, then this one loads the page.
      const confirm = new URL(page.url());
      confirm.searchParams.set("returnTo", "/o");
      const tab = await page.context().newPage();
      await tab.goto(confirm.toString());
      await tab.getByLabel("Authentication code").fill("246810");
      await tab.getByRole("button", { name: "Confirm" }).click();
      await tab.waitForURL(/\/o(\/|$|\?)/);
      await tab.close();
      await slow();
      await page.goto(sales);
    }
    await expect(region.getByText("Key made.")).toBeVisible({ timeout: 80_000 });
  });
}
