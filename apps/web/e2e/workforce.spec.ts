import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Nothing in the web app starts an agent yet: run one Data Analyst task as the worker would. */
function runAgentTask(page: Page): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  return execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_costs", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  }).trim();
}

test("workforce: the hierarchy shows each agent's runs, an agent's page its definition, evals and executions, and a run its transcript", async ({
  browser,
}) => {
  const page = await onboard(browser, `workforce-${Date.now()}@example.test`, "Crew Co", "Main");
  await openPage(page, "AI team");
  await expect(page.getByRole("region", { name: "AI CMO" }).getByRole("listitem", { name: "CMO planner" })).toBeVisible();
  const analytics = page.getByRole("region", { name: "Reporting" });
  await expect(analytics.getByRole("listitem", { name: "Data analyst" })).toContainText("No runs");
  await expect(page.getByRole("region", { name: "Tests", exact: true })).toContainText("No AI helpers here yet");

  expect(runAgentTask(page)).toBe("qa_review");
  await page.reload();
  await expect(analytics.getByRole("listitem", { name: "Data analyst" })).toContainText("1 run: 1 succeeded");
  await expect(page.getByRole("region", { name: "Summary" })).toContainText("Runs, last 30 days1");

  await analytics.getByRole("link", { name: "Data analyst" }).click();
  await expect(page.getByRole("heading", { name: "Data analyst" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Activity" })).toContainText("1 run: 1 succeeded");
  // The rest of the agent's page is a tab away: what it does, its versions, its instructions.
  await page.getByRole("tab", { name: "What it does" }).click();
  const definition = page.getByRole("region", { name: "Definition" });
  // The id and version sit under the technical details, out of the plain description.
  await definition.getByRole("button", { name: "Show technical details" }).click();
  await expect(definition).toContainText("d10.data_analyst@1");
  await expect(definition).toContainText("Every action");
  await expect(definition).toContainText("Invalid answer: an analyst on your team");
  await page.getByRole("tab", { name: "Versions and tests" }).click();
  const version = page.getByRole("region", { name: "Versions" }).getByRole("listitem", { name: "Version 1" });
  await expect(version).toContainText("Active");
  await expect(version).toContainText("Not evaluated yet");
  await page.getByRole("tab", { name: "Instructions" }).click();
  await expect(page.getByRole("region", { name: "Instructions" })).toContainText("You are the data analyst");

  await page.getByRole("tab", { name: "Overview" }).click();
  const executions = page.getByRole("region", { name: "Recent runs" });
  await expect(executions.getByRole("row")).toHaveCount(2);
  await expect(executions.getByRole("row").nth(1)).toContainText("Succeeded");
  await executions.getByRole("link", { name: "Handed over" }).click();
  await expect(executions.getByText("No runs were handed over")).toBeVisible();
  await executions.getByRole("link", { name: "All" }).click();

  // One run: what came out, the checks, and each model call with its redacted transcript.
  await executions.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(page.getByRole("heading", { name: "Data analyst run" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Outcome" })).toContainText("Succeeded");
  await expect(page.getByRole("region", { name: "Output" })).toContainText("Summary");
  await expect(page.getByRole("region", { name: "Checks" })).toContainText("The output checks found nothing.");
  const call = page.getByRole("region", { name: "AI model calls" }).getByRole("listitem", { name: "Call 1" });
  await call.getByText("Transcript").click();
  await expect(call).toContainText("Nothing needed removing.");
  await expect(call.getByRole("region", { name: "Instructions sent" })).toContainText("You are the data analyst");
  await expect(call.getByRole("region", { name: "Input sent" })).toContainText('contract="data_analyst.request@1"');
  await expect(call.getByRole("region", { name: "Answer" })).toContainText("summary");
  await page.getByRole("region", { name: "Outcome" }).getByRole("link", { name: "The work it was part of" }).click();
  await expect(page).toHaveURL(/\/workflows\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Weekly review (version 1)" })).toBeVisible();
});
