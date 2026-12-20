import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Nothing in the web app starts an agent yet: run one Data Analyst task as the worker would. */
function runAgentTask(page: Page): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_costs", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
}

test("costs: an agent's model calls are attributed to its department, agent and brand", async ({ browser }) => {
  const page = await onboard(browser, `costs-${Date.now()}@example.test`, "Ledger Labs", "Main");
  await openPage(page, "Costs");
  await expect(page.getByRole("heading", { name: "Costs", exact: true })).toBeVisible();
  await expect(page.getByText("No AI use in this period")).toBeVisible();
  const limits = page.getByRole("region", { name: "Spend limits" });
  await expect(limits.getByText("$0.00 of $25.00 (platform default)")).toBeVisible();

  runAgentTask(page);
  await page.reload();
  const byDepartment = page.getByRole("region", { name: "Costs by department" });
  // Cells: name, cost, share, calls, attempts, input tokens, output tokens. The fake model
  // provider used locally and in CI is free, so the cost is zero and has no share.
  const analytics = byDepartment.getByRole("row", { name: /^Reporting/ });
  await expect(analytics.getByRole("cell")).toHaveText(["Reporting", "$0.00", "–", "1", "1", /^[1-9][\d,]*$/, /^[1-9][\d,]*$/]);
  const total = byDepartment.getByRole("row", { name: /^Total \(USD\)/ });
  await expect(total.getByRole("cell").nth(3)).toHaveText("1");
  await expect(total.getByRole("cell").nth(5)).toHaveText(await analytics.getByRole("cell").nth(5).innerText());

  await page.getByLabel("Group by").selectOption({ label: "AI team member" });
  await page.getByRole("button", { name: "Show" }).click();
  await expect(page.getByRole("region", { name: "Costs by AI team member" }).getByRole("row", { name: /^Data analyst \(version 1\)/ })).toBeVisible();

  await page.getByLabel("Group by").selectOption({ label: "Brand" });
  await page.getByLabel("AI use for").selectOption({ label: "The whole organization" });
  await page.getByRole("button", { name: "Show" }).click();
  const byBrand = page.getByRole("region", { name: "Costs by brand" });
  await expect(byBrand.getByText("Costs by brand, the organization")).toBeVisible();
  await expect(byBrand.getByRole("row", { name: /^Main/ })).toBeVisible();

  // A period that ends before it starts falls back to this month and says so.
  await page.getByLabel("From").fill("2026-12-31");
  await page.getByLabel("To").fill("2026-12-01");
  await page.getByRole("button", { name: "Show" }).click();
  await expect(page.getByText("The period must end on or after its first day. Showing this month instead.")).toBeVisible();
});
