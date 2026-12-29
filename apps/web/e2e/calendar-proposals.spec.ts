import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/** No agent proposes calendar changes in the product yet: have a test agent run do it. */
function agentProposes(page: Page, change: string, reason: string): string {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\/calendar\/([^/?]+)/.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a calendar entry: ${page.url()}`);
  const out = execFileSync(
    "uv",
    ["run", "python", "-m", "tests.e2e_propose_calendar_change", match[1]!, match[2]!, match[3]!, change, reason],
    { cwd: path.join(__dirname, "..", "..", "api"), encoding: "utf8" },
  );
  // The test modules it borrows from may log first; the status is the last line.
  return out.trim().split("\n").at(-1) ?? "";
}

test("calendar proposals: an AI agent's changes wait for a person, who accepts or rejects them", async ({ browser }) => {
  // Two agent runs in a subprocess each: close to the default 30 s on two workers.
  test.setTimeout(60_000);
  const page = await onboard(browser, `proposals-${Date.now()}@example.test`, "Proposal Works", "Main");

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Bookings" added.')).toBeVisible();

  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  await page.goto(`${page.url()}?date=2030-03-01`);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill("Goa in the rains");
  await plan.getByLabel("Day").fill("2030-03-12");
  await plan.getByLabel("Time").fill("09:30");
  await plan.getByLabel("Channel and format").selectOption({ label: "Instagram reel" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Bookings" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText('"Goa in the rains" planned.')).toBeVisible();
  await page.getByRole("link", { name: /Goa in the rains/ }).first().click();
  await expect(page.getByRole("heading", { name: "Goa in the rains" })).toBeVisible();

  // At the default autonomy (L1) the agent only advises: the entry stays as it was.
  expect(agentProposes(page, "topic=Goa monsoon getaways", "Searches for monsoon getaways are rising")).toBe("pending");
  await page.goto(page.url().replace(/\/calendar\/.*$/, "/calendar?date=2030-03-01"));
  const waiting = page.getByRole("region", { name: "Changes the AI suggests" });
  await expect(waiting).toContainText("One change waits for you to accept or reject.");
  await waiting.getByRole("link", { name: "Goa in the rains" }).click();
  await expect(page.getByRole("heading", { name: "Goa in the rains" })).toBeVisible();

  const advice = page.getByRole("article", { name: "Suggestion: Searches for monsoon getaways are rising" });
  await expect(advice).toContainText("Content strategist (version 1)");
  await expect(advice).toContainText("Waiting for a person");
  await expect(advice).toContainText("Topic: Goa in the rains → Goa monsoon getaways");
  await expect(advice).toContainText("The AI only advises here (AI permissions level 1), so a person decides.");
  await advice.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByRole("heading", { name: "Goa monsoon getaways" })).toBeVisible();
  await expect(advice).toContainText("Accepted by a person on");
  await page.getByRole("button", { name: /^Show every change/ }).click();
  const v2 = page.getByRole("listitem", { name: "Version 2" });
  await expect(v2).toContainText("Changed topic · by you, accepting the AI's suggestion");
  await expect(v2).toContainText("Why: Searches for monsoon getaways are rising");

  // A second proposal is rejected with a note; the entry keeps its status.
  expect(agentProposes(page, "status=in_production", "Start the shoot early")).toBe("pending");
  await page.reload();
  const early = page.getByRole("article", { name: "Suggestion: Start the shoot early" });
  await expect(early).toContainText("Status: Planned → In production");
  // After a reload the form only sends once React has hydrated it; a click before that is lost.
  const reject = early.getByRole("button", { name: "Reject suggestion" });
  // Let the page's entry animation end first: a click during it, on the reloaded and scrolled
  // page, once waited for a stable target until the test ended (locally, 2026-12-22).
  await page.waitForFunction(() =>
    document.getAnimations().every((a) => !(a instanceof CSSAnimation) || a.animationName !== "enter" || a.playState !== "running"),
  );
  await early.getByText("Reject…").click();
  await hydrated(reject);
  await early.getByLabel("Why (optional)").fill("The crew is booked for March 10");
  await reject.click();
  await expect(early).toContainText("Rejected by a person on");
  await expect(early).toContainText("The crew is booked for March 10");
  // The history opened before the reload is still open: a Refresh keeps the place (#open=…).
  await expect(page.getByRole("button", { name: "Hide the history" })).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("listitem", { name: "Version 2" })).toBeVisible();
  await expect(page.getByRole("listitem", { name: "Version 3" })).toHaveCount(0);

  await page.getByRole("link", { name: "Back to the calendar" }).click();
  await expect(page.getByRole("region", { name: "Changes the AI suggests" })).toHaveCount(0);
});
