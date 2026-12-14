import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

const API_DIR = path.join(__dirname, "..", "..", "api");

/** Nothing in the web app starts a workflow yet: seed a run (apps/api/tests/e2e_seed_workflow.py). */
function seedRun(page: Page): { org: string; run: string } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const run = execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_workflow", match[1]!, match[2]!], {
    cwd: API_DIR,
    encoding: "utf8",
  });
  return { org: match[1]!, run: run.trim() };
}

/** Moves a task and publishes its event as the outbox relay would (apps/api/tests/e2e_live_change.py). */
function moveTask(org: string, run: string, key: string, target: string): void {
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_live_change", org, run, key, target], {
    cwd: API_DIR,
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

test("workflows: the pages update without a reload when a task moves", async ({ browser }) => {
  const page = await onboard(browser, `workflows-live-${Date.now()}@example.test`, "Lively Co", "Main");
  await page.getByRole("link", { name: "Workflows" }).click();
  const { org, run } = seedRun(page);
  await page.reload();
  await page.getByRole("link", { name: "Weekly review (version 1)" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Live: this page updates as work moves." })).toBeVisible();

  const graph = page.getByRole("region", { name: "Task graph" });
  const review = graph.getByRole("listitem", { name: "Task brand-review" });
  await expect(review.getByText("Draft", { exact: true })).toBeVisible();
  moveTask(org, run, "brand-review", "planned");
  await expect(review.getByText("Planned", { exact: true })).toBeVisible({ timeout: 10_000 });

  await page.getByRole("link", { name: "Workflows", exact: true }).first().click();
  const row = page.getByRole("row", { name: /Weekly review \(version 1\)/ });
  await expect(row).toContainText("3 tasks: 1 draft, 1 planned, 1 qa review");
  await expect(page.getByRole("status").filter({ hasText: "Live: this page updates as work moves." })).toBeVisible();
  moveTask(org, run, "sign-off", "planned");
  await expect(row).toContainText("3 tasks: 2 planned, 1 qa review", { timeout: 10_000 });
});
