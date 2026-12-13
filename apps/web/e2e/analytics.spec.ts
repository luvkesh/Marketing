import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("analytics: a demo KPI traces to its raw records and never reaches live numbers", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `kpi-${stamp}@example.test`, "Metric Works", "Main");
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`kpi-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill("2026-11-01");
  await account.getByLabel("To").fill("2026-11-30");
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  await page.getByRole("link", { name: "Analytics", exact: true }).click();
  await expect(page.getByText("No KPI selected")).toBeVisible();
  await page.getByLabel("KPI", { exact: true }).selectOption({ value: "ctr" });
  await page.getByLabel("From").fill("2026-11-01");
  await page.getByLabel("To").fill("2026-11-30");
  await page.getByLabel("Data", { exact: true }).selectOption({ value: "demo" });
  await page.getByRole("button", { name: "Calculate" }).click();
  await page.waitForURL(/calculation=/);

  const result = page.getByRole("region", { name: "KPI result" });
  await expect(result.getByText(/^\d+(\.\d+)?%$/)).toBeVisible();
  await expect(result.getByText("Demo data").filter({ visible: true })).toBeVisible();
  await expect(result.getByText(/Calculated · demo realm/)).toBeVisible();

  await result.getByRole("button", { name: "Inspect" }).click();
  const inspector = page.getByRole("dialog", { name: "How Click-through rate was calculated" });
  await expect(inspector.getByText("clicks / impressions * 100")).toBeVisible();
  await expect(inspector.getByRole("row", { name: /^clicks [\d,]+$/ })).toBeVisible();
  await expect(inspector.getByRole("row", { name: /^impressions [\d,]+$/ })).toBeVisible();
  await expect(inspector.getByText("Observations (60)")).toBeVisible();
  await expect(inspector.getByText(/^SHA-256 [0-9a-f]{64}$/)).toBeVisible();
  await expect(inspector.getByText("Fresh", { exact: true })).toBeVisible();
  await expect(inspector.getByText(/should sync at least every 36 hours\.$/)).toBeVisible();
  await expect(result.getByText("Stale data")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(inspector).toBeHidden();

  // The same KPI over live data has nothing to use: unavailable, never zero.
  await page.getByLabel("Data", { exact: true }).selectOption({ value: "live" });
  await page.getByRole("button", { name: "Calculate" }).click();
  await expect(result.getByText("Unavailable, not zero")).toBeVisible();
  await expect(result.getByText("no data for this scope and period", { exact: true })).toBeVisible();
  await expect(result.getByText("—")).toBeVisible();
  await expect(result.getByText("Demo data").filter({ visible: true })).toHaveCount(0);
});
