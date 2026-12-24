import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Asks the real Action Gateway for an ads spend (apps/api/tests/e2e_budget_spend.py). */
function spend(page: Page, day: string, totalMinor: number): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return execFileSync("uv", ["run", "python", "-m", "tests.e2e_budget_spend", match[1]!, match[2]!, day, String(totalMinor)], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  }).trim();
}

test("budgets: an owner makes one with a second factor, spends are held against it, and retiring it stops them", async ({
  browser,
}) => {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const page = await onboard(browser, `budgets-${Date.now()}@example.test`, "Thrift Co", "Main");
  await openPage(page, "Budgets");
  await expect(page.getByText("No budgets yet")).toBeVisible();
  // Without a budget, the gateway refuses every spend.
  expect(spend(page, today, 100)).toBe("deny");

  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name", { exact: true }).fill("Paid media");
    await make.getByLabel("First day").fill(today);
    await make.getByLabel("Limit", { exact: true }).fill("5000");
  };
  await fill();
  // Make budget goes straight on to the second factor, and makes it on the way back.
  await make.getByRole("button", { name: "Make budget" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/budgets$/);
  await expect(page.getByText("Budget made. Spends in its currency and scope are held against it from now on.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Paid media" })).toBeVisible();
  const budget = page.getByRole("region", { name: "Budget", exact: true });
  await expect(budget.getByText("₹0.00 used of ₹5,000.00. ₹5,000.00 left.")).toBeVisible();

  // ₹1,200 is held against it; ₹4,000 more would pass the hard limit and is refused.
  expect(spend(page, today, 120_000)).toBe("allow");
  expect(spend(page, today, 400_000)).toBe("deny");
  await page.reload();
  await expect(budget.getByText("₹1,200.00 used of ₹5,000.00. ₹3,800.00 left.")).toBeVisible();
  await expect(page.getByRole("meter", { name: "Paid media used" })).toHaveAttribute("aria-valuenow", "24");
  const held = page.getByRole("region", { name: "Money set aside" }).getByRole("listitem");
  await expect(held).toHaveCount(1);
  await expect(held.first()).toContainText("₹1,200.00");
  await expect(held.first()).toContainText("Held");
  await expect(held.first()).toContainText("Change an ad budget");

  // Lowering applies at once and is a new version.
  const change = page.getByRole("region", { name: "Change the budget" });
  await change.getByLabel("Limit (INR)").fill("4000");
  await change.getByLabel("Note (optional)").fill("Quiet month");
  await change.getByRole("button", { name: "Save changes" }).click();
  await expect(change.getByText("Saved as version 2: ₹4,000.00, hard.")).toBeVisible();
  await expect(budget.getByText("₹1,200.00 used of ₹4,000.00. ₹2,800.00 left.")).toBeVisible();
  // The field then shows the saved limit, written as before, and the note starts empty.
  await expect(change.getByLabel("Limit (INR)")).toHaveValue("4000.00");
  await expect(change.getByLabel("Note (optional)")).toHaveValue("");
  const history = page.getByRole("region", { name: "History" });
  await expect(history.getByRole("listitem").first()).toContainText("Version 2");
  await expect(history.getByRole("listitem").first()).toContainText("Quiet month");

  // Retired, it limits nothing, so nothing can be spent against it.
  await page.getByRole("region", { name: "Retire the budget" }).getByRole("button", { name: "Retire budget" }).click();
  await expect(page.getByText("Budget retired. It no longer limits anything; what it held stays on record.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Change the budget" })).toHaveCount(0);
  expect(spend(page, today, 100)).toBe("deny");
  await page.getByRole("link", { name: "All budgets" }).click();
  await expect(page.getByText("No budgets yet")).toBeVisible();
  await expect(page.getByRole("region", { name: "Retired budgets" }).getByRole("link", { name: "Paid media" })).toBeVisible();
});

test("budgets: what an ad account reports it spent counts, even with nothing reserved for it", async ({ browser }) => {
  const zone = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });
  const today = zone.format(new Date());
  // The last day is tomorrow, so the budget still runs when midnight passes during the test.
  const tomorrow = zone.format(new Date(Date.now() + 86_400_000));
  const daysAgo = (n: number) => zone.format(new Date(Date.now() - n * 86_400_000));
  const page = await onboard(browser, `budget-spend-${Date.now()}@example.test`, "Thrift Co", "Main");

  // The simulated Meta Ads account comes with a campaign the brand ran before connecting it
  // (30 days, ending yesterday), which the product never reserved for.
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await page.getByLabel("Display name").fill("Meta account");
  await page.getByLabel("Account ID").fill(`ads-${Date.now()}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Meta account account" });
  await account.getByText("Sync numbers").click();
  await expect(account.getByLabel("Data")).toHaveValue("campaign_spend");
  await account.getByLabel("From").fill(daysAgo(30));
  await account.getByLabel("To").fill(daysAgo(1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced: stored \d+ new or changed numbers/)).toBeVisible();

  // A ₹1,000 budget over those days: the campaign already spent past it.
  await openPage(page, "Budgets");
  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name", { exact: true }).fill("Meta spend");
    await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
    await make.getByLabel("First day").fill(daysAgo(30));
    await make.getByLabel("Last day (optional)").fill(tomorrow);
    await make.getByLabel("Limit", { exact: true }).fill("1000");
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/budgets$/);
  await expect(page.getByRole("heading", { name: "Meta spend" })).toBeVisible();

  const budget = page.getByRole("region", { name: "Budget", exact: true });
  await expect(budget.getByText(/over the limit\.$/)).toBeVisible();
  // The last three days are still estimates; older days are confirmed.
  await expect(budget.getByText(/^₹[\d,]+\.\d\d spent, ₹[\d,]+\.\d\d of it confirmed\.$/)).toBeVisible();
  await expect(page.getByRole("meter", { name: "Meta spend used" })).toHaveAttribute("aria-valuenow", "100");
  const campaigns = page.getByRole("region", { name: "Ad campaigns" }).getByRole("listitem");
  await expect(campaigns).toHaveCount(1);
  await expect(campaigns.first()).toContainText(/Meta Ads campaign no\. \d+/);
  await expect(campaigns.first()).toContainText("Meta account");
  await expect(campaigns.first()).toContainText("Nothing set aside");
  await expect(campaigns.first()).toContainText("Nothing set aside for it");
  await expect(page.getByRole("region", { name: "By period" }).getByText("not all confirmed")).toBeVisible();

  // Nothing more fits: the gateway counts the same spend.
  expect(spend(page, today, 100)).toBe("deny");
});
