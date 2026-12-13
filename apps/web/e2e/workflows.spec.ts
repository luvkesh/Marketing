import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/** Nothing in the web app starts a workflow yet: seed a run (apps/api/tests/e2e_seed_workflow.py). */
function seedRun(page: Page): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_workflow", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
}

test("workflows: a run shows its task graph and can be paused and resumed", async ({ browser }) => {
  const page = await onboard(browser, `workflows-${Date.now()}@example.test`, "Steady Co", "Main");
  await page.getByRole("link", { name: "Workflows" }).click();
  await expect(page.getByRole("heading", { name: "Workflows", exact: true })).toBeVisible();
  await expect(page.getByText("No workflow runs yet")).toBeVisible();

  seedRun(page);
  await page.reload();
  const row = page.getByRole("row", { name: /Weekly review \(version 1\)/ });
  await expect(row).toContainText("In progress");
  await expect(row).toContainText("3 tasks:");
  await row.getByRole("link", { name: "Weekly review (version 1)" }).click();

  const graph = page.getByRole("region", { name: "Task graph" });
  const first = graph.getByRole("list", { name: "Step 1" });
  const analyse = first.getByRole("listitem", { name: "Task analyse" });
  await expect(analyse).toContainText("Agent d10.data_analyst (version 1)");
  await expect(analyse).toContainText("Waits for");
  await expect(analyse).toContainText("Nothing");
  await expect(analyse).toContainText(/1 run, last /);
  const review = graph.getByRole("list", { name: "Step 2" }).getByRole("listitem", { name: "Task brand-review" });
  await expect(review).toContainText("Agent d5.brand_guardian");
  await expect(review).toContainText("Not run yet");
  const signOff = graph.getByRole("list", { name: "Step 3" }).getByRole("listitem", { name: "Task sign-off" });
  await expect(signOff).toContainText("A person");
  await expect(signOff).toContainText("analyse, brand-review");

  // Pausing needs a reason; the run then resumes to where it was.
  const run = page.getByRole("region", { name: "Run" });
  await run.getByLabel("Why pause it").fill("Brand review this week");
  await run.getByRole("button", { name: "Pause run" }).click();
  await expect(page.getByText("The run is paused. Its tasks start nothing new until it is resumed.")).toBeVisible();
  await expect(run.getByText("Paused", { exact: true })).toBeVisible();
  await expect(run).toContainText("resumes to in progress");
  await expect(run).toContainText("Brand review this week");

  await run.getByRole("button", { name: "Resume run" }).click();
  await expect(page.getByText("The run is resumed.")).toBeVisible();
  await expect(run.getByText("In progress", { exact: true })).toBeVisible();
  await expect(run.getByRole("button", { name: "Pause run" })).toBeVisible();

  await page.getByRole("link", { name: "Workflows", exact: true }).first().click();
  await page.getByRole("link", { name: "Paused or blocked" }).click();
  await expect(page.getByText("No paused or blocked runs")).toBeVisible();
});
