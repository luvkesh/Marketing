import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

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
  await page.getByRole("link", { name: "Budgets" }).click();
  await expect(page.getByText("No budgets yet")).toBeVisible();
  // Without a budget, the gateway refuses every spend.
  expect(spend(page, today, 100)).toBe("deny");

  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name").fill("Paid media");
    await make.getByLabel("First day").fill(today);
    await make.getByLabel("Limit", { exact: true }).fill("5000");
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await expect(make.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await make.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/budgets$/);
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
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
  const held = page.getByRole("region", { name: "Reservations" }).getByRole("listitem");
  await expect(held).toHaveCount(1);
  await expect(held.first()).toContainText("₹1,200.00");
  await expect(held.first()).toContainText("Held");
  await expect(held.first()).toContainText("Ads budget change");

  // Lowering applies at once and is a new version.
  const change = page.getByRole("region", { name: "Change the budget" });
  await change.getByLabel("Limit (INR)").fill("4000");
  await change.getByLabel("Note (optional)").fill("Quiet month");
  await change.getByRole("button", { name: "Save changes" }).click();
  await expect(change.getByText("Saved as version 2: ₹4,000.00, hard.")).toBeVisible();
  await expect(budget.getByText("₹1,200.00 used of ₹4,000.00. ₹2,800.00 left.")).toBeVisible();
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
