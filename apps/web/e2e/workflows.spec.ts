import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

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
  // Sign-up and a seeded run (a fresh `uv run`): about 15 s alone. On a busy CI runner the
  // default 60 s ran out while it opened the run (2026-12-22).
  test.setTimeout(120_000);
  const page = await onboard(browser, `workflows-${Date.now()}@example.test`, "Steady Co", "Main");
  await openPage(page, "Review steps");
  await expect(page.getByRole("heading", { name: "Review steps", exact: true })).toBeVisible();
  await expect(page.getByText("Nothing running yet")).toBeVisible();

  seedRun(page);
  await page.reload();
  const row = page.getByRole("row", { name: /Weekly review \(version 1\)/ });
  await expect(row).toContainText("In progress");
  await expect(row).toContainText("3 tasks:");
  await row.getByRole("link", { name: "Weekly review (version 1)" }).click();

  const graph = page.getByRole("region", { name: "Tasks in order" });
  const first = graph.getByRole("list", { name: "Step 1" });
  const analyse = first.getByRole("listitem", { name: "Task Analyse the results" });
  await expect(analyse).toContainText("Data analyst (AI, version 1)");
  await expect(analyse).toContainText("Waits for");
  await expect(analyse).toContainText("Nothing");
  await expect(analyse).toContainText(/1 run, last /);
  const review = graph.getByRole("list", { name: "Step 2" }).getByRole("listitem", { name: "Task Brand review" });
  await expect(review).toContainText("Brand guardian (AI");
  await expect(review).toContainText("Not run yet");
  const signOff = graph.getByRole("list", { name: "Step 3" }).getByRole("listitem", { name: "Task Sign-off by a person" });
  await expect(signOff).toContainText("A person");
  await expect(signOff).toContainText("Analyse the results, Brand review");
  await expect(signOff.getByRole("link", { name: "Approvals" })).toBeVisible();

  // Pausing needs a reason; the run then resumes to where it was.
  const run = page.getByRole("region", { name: "Run" });
  await run.getByLabel("Why pause it").fill("Brand review this week");
  await run.getByRole("button", { name: "Pause run" }).click();
  await expect(page.getByText("Paused. Its tasks start nothing new until you resume it.")).toBeVisible();
  await expect(run.getByText("Paused", { exact: true })).toBeVisible();
  await expect(run).toContainText("resumes to in progress");
  await expect(run).toContainText("Brand review this week");

  await run.getByRole("button", { name: "Resume run" }).click();
  await expect(page.getByText("Resumed. Its tasks carry on from where they were.")).toBeVisible();
  await expect(run.getByText("In progress", { exact: true })).toBeVisible();
  await expect(run.getByRole("button", { name: "Pause run" })).toBeVisible();

  await openPage(page, "Review steps");
  await page.getByRole("link", { name: "Paused or blocked" }).click();
  await expect(page.getByText("Nothing paused or blocked")).toBeVisible();
});

test("workflows: the pages update without a reload when a task moves", async ({ browser }) => {
  // Sign-up, a seeded run and three Python helpers (each a fresh `uv run`): about 18 s alone.
  // On a busy CI runner it ran out of the default 60 s (2026-12-22).
  test.setTimeout(120_000);
  const page = await onboard(browser, `workflows-live-${Date.now()}@example.test`, "Lively Co", "Main");
  await openPage(page, "Review steps");
  const { org, run } = seedRun(page);
  await page.reload();
  await page.getByRole("link", { name: "Weekly review (version 1)" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Live: this page updates as work moves." })).toBeVisible();

  const graph = page.getByRole("region", { name: "Tasks in order" });
  const review = graph.getByRole("listitem", { name: "Task Brand review" });
  await expect(review.getByText("Draft", { exact: true })).toBeVisible();
  moveTask(org, run, "brand-review", "planned");
  await expect(review.getByText("Planned", { exact: true })).toBeVisible({ timeout: 10_000 });

  await openPage(page, "Review steps");
  const row = page.getByRole("row", { name: /Weekly review \(version 1\)/ });
  await expect(row).toContainText("3 tasks: 1 draft, 1 planned, 1 being checked");
  await expect(page.getByRole("status").filter({ hasText: "Live: this page updates as work moves." })).toBeVisible();
  moveTask(org, run, "sign-off", "planned");
  await expect(row).toContainText("3 tasks: 2 planned, 1 being checked", { timeout: 10_000 });
});
