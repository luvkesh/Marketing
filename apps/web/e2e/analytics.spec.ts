import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("analytics: a demo KPI traces to its raw records and never reaches live numbers", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `kpi-${stamp}@example.test`, "Metric Works", "Main");
  await openPage(page, "Connected accounts");
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`kpi-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill("2026-11-01");
  await account.getByLabel("To").fill("2026-11-30");
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  await openPage(page, "Results");
  await expect(page.getByText("No number chosen yet")).toBeVisible();
  const form = page.getByRole("region", { name: "Check a number" });
  await form.getByLabel("Number", { exact: true }).selectOption({ value: "ctr" });
  await form.getByLabel("From").fill("2026-11-01");
  await form.getByLabel("To", { exact: true }).fill("2026-11-30");
  await form.getByLabel("Data", { exact: true }).selectOption({ value: "demo" });
  await form.getByRole("button", { name: "Calculate" }).click();
  await page.waitForURL(/calculation=/);

  const result = page.getByRole("region", { name: "Your result" });
  await expect(result.getByText(/^\d+(\.\d+)?%$/)).toBeVisible();
  await expect(result.getByText("Demo data").filter({ visible: true })).toBeVisible();
  await expect(result.getByText(/Calculated · demo numbers/)).toBeVisible();

  await result.getByRole("button", { name: "How it was worked out" }).click();
  const inspector = page.getByRole("dialog", { name: "Click rate: how it was worked out" });
  await expect(inspector.getByText("clicks / impressions * 100")).toBeVisible();
  await expect(inspector.getByRole("row", { name: /^Clicks [\d,]+$/ })).toBeVisible();
  await expect(inspector.getByRole("row", { name: /^Times shown [\d,]+$/ })).toBeVisible();
  await expect(inspector.getByText("Readings from your accounts (60)")).toBeVisible();
  await expect(inspector.getByText(/^SHA-256 [0-9a-f]{64}$/)).toBeVisible();
  await expect(inspector.getByText("Fresh", { exact: true })).toBeVisible();
  await expect(inspector.getByText(/should sync at least every 36 hours\.$/)).toBeVisible();
  await expect(result.getByText("Data may be out of date")).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(inspector).toBeHidden();

  // The same KPI over live data has nothing to use: unavailable, never zero.
  await form.getByLabel("Data", { exact: true }).selectOption({ value: "live" });
  await form.getByRole("button", { name: "Calculate" }).click();
  await expect(result.getByText("Unavailable, not zero")).toBeVisible();
  await expect(result.getByText("No readings for these days.", { exact: true })).toBeVisible();
  await expect(result.getByText("—")).toBeVisible();
  await expect(result.getByText("Demo data").filter({ visible: true })).toHaveCount(0);
});

test("analytics: a KPI trend shows each week and opens any point's records", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `trend-${stamp}@example.test`, "Trend Works", "Main");
  await openPage(page, "Connected accounts");
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`trend-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill("2026-11-01");
  await account.getByLabel("To").fill("2026-11-30");
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  await openPage(page, "Results");
  const trend = page.getByRole("region", { name: "Number over time" });
  await expect(trend.getByText("No trend shown")).toBeVisible();
  const filters = page.getByRole("search", { name: "Trend filters" });
  await filters.getByLabel("Number to follow").selectOption({ value: "ctr" });
  await filters.getByLabel("Each point is a").selectOption({ value: "week" });
  await filters.getByLabel("Trend from").fill("2026-11-01");
  await filters.getByLabel("Trend to").fill("2026-11-30");
  await filters.getByLabel("Trend data").selectOption({ value: "demo" });
  await filters.getByRole("button", { name: "Show trend" }).click();
  await page.waitForURL(/trend=ctr/);

  // Whole weeks, Monday to Sunday: 1 November is a Sunday, 30 November a Monday.
  await expect(trend.getByText(/By week, Week of 26 Oct 2026 to Week of 30 Nov 2026 · 6 of 6 points available/)).toBeVisible();
  await expect(trend.getByText("Demo data").first()).toBeVisible();
  const chart = trend.getByRole("img", { name: /^Click rate by week, .*: 6 of 6 points available\.$/ });
  await expect(chart).toBeVisible();
  await chart.focus();
  await page.keyboard.press("Home");
  const readout = trend.getByRole("figure");
  await expect(readout.getByText("Week of 26 Oct 2026", { exact: true })).toBeVisible();
  // Only 1 November falls in that week's synced data: it is shown as partial, not as a drop.
  await expect(readout.getByText("Partial: data for 1 of 7 days", { exact: true })).toBeVisible();

  await trend.getByRole("button", { name: "Show as a table" }).click();
  await expect(trend.getByRole("row")).toHaveCount(7);
  await expect(trend.getByRole("row", { name: /^Week of 30 Nov 2026/ })).toContainText("Partial: data for 1 of 7 days");
  const week = trend.getByRole("row", { name: /^Week of 2 Nov 2026/ });
  await expect(week.getByText(/^\d+(\.\d+)?%$/)).toBeVisible();
  const shown = await week.getByText(/^\d+(\.\d+)?%$/).innerText();
  await week.getByRole("button", { name: "See details" }).click();
  await page.waitForURL(/trend=ctr.*calculation=|calculation=.*trend=ctr/);

  // The stored point is the same number, with its records one click away.
  const result = page.getByRole("region", { name: "Your result" });
  await expect(result.getByText(shown, { exact: true })).toBeVisible();
  await expect(result.getByText(/^2 Nov 2026 to 8 Nov 2026 · Calculated · demo numbers$/)).toBeVisible();
  await result.getByRole("button", { name: "How it was worked out" }).click();
  const inspector = page.getByRole("dialog", { name: "Click rate: how it was worked out" });
  await expect(inspector.getByText("Readings from your accounts (14)")).toBeVisible();
  await page.keyboard.press("Escape");

  // Live data has nothing for this trend: every point is unavailable, never zero.
  await filters.getByLabel("Trend data").selectOption({ value: "live" });
  await filters.getByRole("button", { name: "Show trend" }).click();
  await expect(trend.getByText(/0 of 6 points available/)).toBeVisible();
  await expect(trend.getByText("Unavailable, not zero")).toBeVisible();
  await expect(trend.getByRole("img")).toHaveCount(0);
});

const ist = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

test("analytics: Results opens on key numbers against the days before, real and sample kept apart", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const page = await onboard(browser, `overview-${stamp}@example.test`, "Overview Works", "Main");

  // Nothing yet: the overview says so instead of showing zeros.
  await openPage(page, "Results");
  const overview = page.getByRole("region", { name: "Your key numbers" });
  await expect(overview.getByText("No numbers to compare yet")).toBeVisible();

  await openPage(page, "Connected accounts");
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`overview-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(ist(-60));
  await account.getByLabel("To").fill(ist(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced:/)).toBeVisible();

  // Sample numbers: each tile has a value, what it was, and the change in words.
  await openPage(page, "Results");
  await expect(overview.getByText("Only sample numbers so far")).toBeVisible();
  await overview.getByRole("link", { name: "Sample", exact: true }).click();
  await page.waitForURL(/sample=1/);
  // The forms below follow the switch without a reload.
  await expect(page.getByLabel("Data", { exact: true })).toHaveValue("demo");
  await expect(page.getByRole("search", { name: "Trend filters" }).getByLabel("Trend data")).toHaveValue("demo");
  const tiles = page.getByTestId("overview");
  await expect(overview.getByText("Demo data").first()).toBeVisible();
  const impressions = page.getByTestId("overview-impressions");
  await expect(impressions).toBeVisible();
  await expect(impressions.getByText(/^from [\d,]+ the 30 days before$/)).toBeVisible();
  await expect(impressions.getByTestId("change")).toContainText(/^[↑↓→] (Up [\d.]+%|Down [\d.]+%|No change)/);
  expect(await tiles.getByRole("listitem").count()).toBeGreaterThan(1);

  // Another period keeps the sample numbers; a tile opens its trend.
  await overview.getByRole("link", { name: "7 days", exact: true }).click();
  await page.waitForURL(/days=7/);
  await expect(overview.getByText("Demo data").first()).toBeVisible();
  await impressions.getByRole("link", { name: "See it over time" }).click();
  await page.waitForURL(/trend=impressions/);
  await expect(page.getByRole("region", { name: "Number over time" }).getByText(/points available/)).toBeVisible();
  // The filters show the trend on screen, and the key numbers keep their sample data and period.
  const filters = page.getByRole("search", { name: "Trend filters" });
  await expect(filters.getByLabel("Number to follow")).toHaveValue("impressions");
  await expect(filters.getByLabel("Trend data")).toHaveValue("demo");
  await expect(overview.getByText("Demo data").first()).toBeVisible();
  await filters.getByRole("button", { name: "Show trend" }).click();
  await page.waitForURL(/sample=1.*trend=impressions|trend=impressions.*sample=1/);
  await expect(page).toHaveURL(/days=7/);
  await expect(overview.getByText("Demo data").first()).toBeVisible();
  await expect(page.getByLabel("Data", { exact: true })).toHaveValue("demo");
});
