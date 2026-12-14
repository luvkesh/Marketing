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
  const form = page.getByRole("region", { name: "Calculate a KPI" });
  await form.getByLabel("KPI", { exact: true }).selectOption({ value: "ctr" });
  await form.getByLabel("From").fill("2026-11-01");
  await form.getByLabel("To").fill("2026-11-30");
  await form.getByLabel("Data", { exact: true }).selectOption({ value: "demo" });
  await form.getByRole("button", { name: "Calculate" }).click();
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
  await form.getByLabel("Data", { exact: true }).selectOption({ value: "live" });
  await form.getByRole("button", { name: "Calculate" }).click();
  await expect(result.getByText("Unavailable, not zero")).toBeVisible();
  await expect(result.getByText("no data for this scope and period", { exact: true })).toBeVisible();
  await expect(result.getByText("—")).toBeVisible();
  await expect(result.getByText("Demo data").filter({ visible: true })).toHaveCount(0);
});

test("analytics: a KPI trend shows each week and opens any point's records", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `trend-${stamp}@example.test`, "Trend Works", "Main");
  await page.getByRole("link", { name: "Integrations", exact: true }).click();
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`trend-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill("2026-11-01");
  await account.getByLabel("To").fill("2026-11-30");
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  await page.getByRole("link", { name: "Analytics", exact: true }).click();
  const trend = page.getByRole("region", { name: "KPI trend" });
  await expect(trend.getByText("No trend shown")).toBeVisible();
  const filters = page.getByRole("search", { name: "Trend filters" });
  await filters.getByLabel("Trend KPI").selectOption({ value: "ctr" });
  await filters.getByLabel("Each point is a").selectOption({ value: "week" });
  await filters.getByLabel("Trend from").fill("2026-11-01");
  await filters.getByLabel("Trend to").fill("2026-11-30");
  await filters.getByLabel("Trend data").selectOption({ value: "demo" });
  await filters.getByRole("button", { name: "Show trend" }).click();
  await page.waitForURL(/trend=ctr/);

  // Whole weeks, Monday to Sunday: 1 November is a Sunday, 30 November a Monday.
  await expect(trend.getByText(/By week, Week of 26 Oct 2026 to Week of 30 Nov 2026 · 6 of 6 points available/)).toBeVisible();
  await expect(trend.getByText("Demo data").first()).toBeVisible();
  const chart = trend.getByRole("img", { name: /^Click-through rate by week, .*: 6 of 6 points available\.$/ });
  await expect(chart).toBeVisible();
  await chart.focus();
  await page.keyboard.press("Home");
  const readout = trend.getByRole("figure");
  await expect(readout.getByText("Week of 26 Oct 2026", { exact: true })).toBeVisible();
  // Only 1 November falls in that week's synced data: it is shown as partial, not as a drop.
  await expect(readout.getByText("Partial: data for 1 of 7 days", { exact: true })).toBeVisible();

  await trend.getByText("Table view").click();
  await expect(trend.getByRole("row")).toHaveCount(7);
  await expect(trend.getByRole("row", { name: /^Week of 30 Nov 2026/ })).toContainText("Partial: data for 1 of 7 days");
  const week = trend.getByRole("row", { name: /^Week of 2 Nov 2026/ });
  await expect(week.getByText(/^\d+(\.\d+)?%$/)).toBeVisible();
  const shown = await week.getByText(/^\d+(\.\d+)?%$/).innerText();
  await week.getByRole("button", { name: "Inspect" }).click();
  await page.waitForURL(/trend=ctr.*calculation=|calculation=.*trend=ctr/);

  // The stored point is the same number, with its records one click away.
  const result = page.getByRole("region", { name: "KPI result" });
  await expect(result.getByText(shown, { exact: true })).toBeVisible();
  await expect(result.getByText(/^2026-11-02 to 2026-11-08 · Calculated · demo realm$/)).toBeVisible();
  await result.getByRole("button", { name: "Inspect" }).click();
  const inspector = page.getByRole("dialog", { name: "How Click-through rate was calculated" });
  await expect(inspector.getByText("Observations (14)")).toBeVisible();
  await page.keyboard.press("Escape");

  // Live data has nothing for this trend: every point is unavailable, never zero.
  await filters.getByLabel("Trend data").selectOption({ value: "live" });
  await filters.getByRole("button", { name: "Show trend" }).click();
  await expect(trend.getByText(/0 of 6 points available/)).toBeVisible();
  await expect(trend.getByText("Unavailable, not zero")).toBeVisible();
  await expect(trend.getByRole("img")).toHaveCount(0);
});
