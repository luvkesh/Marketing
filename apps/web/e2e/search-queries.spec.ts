import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const QUESTION = "Which searches should we write for?";

/**
 * Live Search Console needs the customer's Google OAuth client, and the AI keyword analyst needs
 * a live model: the test helper stores October query rows as a sync does,
 * and asks the analyst as the brand's owner, doing what the workflow does. Returns the
 * helper's last output line (the modules it borrows from may log first).
 */
function helper(page: Page, ...args: string[]): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const [command, ...rest] = args;
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_search_queries", command!, match[1]!, match[2]!, ...rest], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return out.trim().split("\n").at(-1) ?? "";
}

test("search queries: branded split by the brand's terms, cited in research, clusters accepted by a person", async ({
  browser,
}) => {
  const page = await onboard(browser, `queries-${Date.now()}@example.test`, "Query Works", "Main");
  await openPage(page, "Research");
  await page.waitForURL(/\/research$/);
  expect(helper(page, "seed")).toMatch(/^[0-9a-f-]{36}$/);

  await page.getByRole("link", { name: "Search queries", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Search queries", level: 1 })).toBeVisible();
  await expect(page.getByText("No reports yet")).toBeVisible();

  // Search terms are case folded and match whole words.
  const terms = page.getByRole("region", { name: "Search terms" });
  await terms.getByLabel("Your name as people search it").fill("AerTrip");
  await terms.getByRole("button", { name: "Add name" }).click();
  await expect(terms.getByText('Search term "aertrip" added.')).toBeVisible();
  await expect(terms.getByRole("list", { name: "Search terms" })).toContainText("aertrip");

  const make = page.getByRole("region", { name: "Make a report" });
  await make.getByLabel("From").fill("2026-10-01");
  await make.getByLabel("To").fill("2026-10-03");
  // Only live searches are connected, so there is no Demo choice to make.
  await expect(make.getByLabel("Data")).toHaveCount(0);
  await make.getByRole("button", { name: "Make the report" }).click();

  // Measurement sums the rows in code: three days, five queries.
  await expect(page.getByRole("heading", { name: "Search queries, 2026-10-01 to 2026-10-03", level: 1 })).toBeVisible();
  await expect(page.getByText("Final", { exact: true })).toBeVisible();
  const totals = page.getByRole("region", { name: "Totals" });
  await expect(totals).toContainText("5 searches · 67 clicks · 1,200 times shown · 5.58% clicked · place 5.3 in results");
  await expect(totals).toContainText("2 searches · 25 clicks · 70 times shown · 35.71% clicked · place 1.1 in results");
  await expect(totals).toContainText("3 searches · 42 clicks · 1,130 times shown · 3.72% clicked · place 5.6 in results");
  const table = page.getByRole("table", { name: "Top 5 searches by clicks" });
  await expect(table.getByRole("row", { name: /cheap flights delhi to goa/ })).toContainText("4.00%");
  await expect(table.getByRole("row", { name: /aertrip\.com login/ })).toContainText("Your name");
  await expect(table.getByRole("row", { name: /aertrips deals/ })).toContainText("Other");

  // The analyst is active (live evaluation of 2026-12-14): the report can be cited and analysed.
  const analyse = page.getByRole("region", { name: "Ask the AI keyword analyst" });
  await analyse.getByRole("button", { name: "Use in research" }).click();
  await expect(analyse).not.toContainText("The AI keyword analyst is not active yet");
  await expect(page.getByText("Cited in research", { exact: true })).toBeVisible();
  await expect(analyse.getByRole("button", { name: "Ask the AI keyword analyst" })).toBeVisible();

  const report = page.url().split("/").at(-1)!;
  expect(helper(page, "ask", report, QUESTION)).toMatch(/^answered /);
  await page.reload();
  const asked = page.getByRole("region", { name: "Questions about this report" });
  await expect(asked).toContainText("Keyword analyst · Answered");
  await asked.getByRole("link", { name: QUESTION }).click();

  await expect(page.getByRole("heading", { name: QUESTION, level: 1 })).toBeVisible();
  await expect(page.getByText("Keyword analyst", { exact: true })).toBeVisible();
  // The numbers in each proposal are summed from the report's rows, not written by the model.
  const goa = page.getByRole("article", { name: "Proposed: Cheap flights to Goa" });
  await expect(goa).toContainText("Commercial");
  await expect(goa.getByRole("list", { name: "Search queries in this topic" })).toContainText("goa monsoon packages");
  await expect(goa).toContainText(
    "People compare fares and packages before the monsoon. Search Console, 2026-10-01 to 2026-10-03: 2 queries, 40 clicks, 1090 impressions, click-through rate 3.67%; 0 of 2 branded by the brand's search terms.",
  );
  await expect(goa).toContainText("Grade A");
  await goa.getByRole("button", { name: "Accept as a finding" }).click();
  await expect(goa).toContainText(/Accepted by a person on \d{1,2} \w{3} \d{4}\./);

  await goa.getByRole("link", { name: "See it in research" }).click();
  await expect(page.getByRole("heading", { name: "Research", level: 1 })).toBeVisible();
  await expect(page.getByRole("article", { name: /People compare fares and packages before the monsoon\./ })).toBeVisible();
});
