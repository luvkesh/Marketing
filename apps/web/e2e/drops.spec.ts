import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

test("drops: a number's fix screen shows where it fell and opens a fix's page", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const page = await onboard(browser, `drops-${stamp}@example.test`, "Drop Works", "Main");

  // Sample readings for the last two months, so the last 30 days have a period before them.
  await openPage(page, "Connected accounts");
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`drops-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(-60));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced/)).toBeVisible();

  // Real numbers: nothing fell, so Results lists no drops.
  await openPage(page, "Results");
  await expect(page.getByRole("heading", { name: "Your key numbers" })).toBeVisible();
  await expect(page.getByTestId("drops")).toHaveCount(0);

  // The fix screen for one number, on the sample numbers.
  const results = new URL(page.url());
  await page.goto(`${results.pathname}/drops/impressions?days=30&sample=1`);
  await expect(page.getByRole("heading", { name: /^Fix a drop: / })).toBeVisible();
  await expect(page.getByText("Demo data", { exact: true }).first()).toBeVisible();
  const hero = page.getByTestId("drop-hero");
  await expect(hero.getByTestId("change")).toContainText(/Up [\d.]+%|Down [\d.]+%|No change/);
  await expect(page.getByRole("heading", { name: "Where it fell" })).toBeVisible();
  await expect(page.getByTestId("channels").getByRole("listitem")).not.toHaveCount(0);
  const fixes = page.getByTestId("fixes").getByRole("link");
  await expect(fixes).toHaveCount(4);
  await expect(fixes.first()).toContainText("Start here");

  // A fix opens the page where the work is done.
  await page.getByTestId("fix-plan_posts").click();
  await page.waitForURL(/\/calendar\/month-plan/);

  // Results is one click back, keeping the period and the sample numbers.
  await page.goBack();
  await page.getByRole("link", { name: "Back to Results" }).click();
  await page.waitForURL(/\/analytics\?days=30&sample=1/);
  await expect(page.getByRole("heading", { name: "Your key numbers" })).toBeVisible();
});
