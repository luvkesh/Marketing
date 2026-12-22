import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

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
  await expect(page.getByRole("region", { name: "Where sales came from" }).getByText("Shared equally")).toBeVisible();

  const keys = page.getByRole("region", { name: "Send orders from your systems" });
  await keys.getByRole("button", { name: "Make a key" }).click();
  await keys.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/sales/);
  // Back on a freshly loaded page: a click before React owns the form is a plain form post,
  // which shows no result (CI once lost "Key made." this way).
  const makeKey = page.getByRole("region", { name: "Send orders from your systems" }).getByRole("button", { name: "Make a key" });
  await hydrated(makeKey);
  await makeKey.click();
  const region = page.getByRole("region", { name: "Send orders from your systems" });
  // On a busy CI runner the button was still "Saving…" after the default 15 s (PR 447 notes);
  // six copies at once on four cores take about 2 s here. A key that is never made still fails.
  await expect(region.getByText("Key made.")).toBeVisible({ timeout: 60_000 });
  await expect(region.getByText("Copy it now: it is not shown again.", { exact: false })).toBeVisible();
  await expect(region.getByTestId("ingestion-keys").getByText("In use")).toBeVisible();
  await page.reload();
  await expect(page.getByText("Copy it now", { exact: false })).toHaveCount(0);
});
