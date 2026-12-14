import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

const monthName = (iso: string) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long", year: "numeric" }).format(new Date(`${iso}T00:00:00Z`));

/**
 * The planner stays a draft until a live evaluation, so the product cannot draft plans yet:
 * have the test helper do what the monthly plan workflow does. Returns the plan's month.
 */
function planDrafted(page: Page, kind: "proposed" | "escalated"): { status: string; month: string } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_monthly_plan", match[1]!, match[2]!, kind], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  // The test modules it borrows from may log first; the result is the last line.
  const [status, , month] = (out.trim().split("\n").at(-1) ?? "").split(" ");
  return { status: status ?? "", month: monthName(month ?? "") };
}

test("monthly plans: a person approves the planner's month or rejects an escalated one", async ({ browser }) => {
  const page = await onboard(browser, `plans-${Date.now()}@example.test`, "Plan Works", "Main");

  await page.getByRole("link", { name: "Objectives", exact: true }).click();
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByRole("button", { name: "Create objective" }).click();
  await expect(page.getByText('Objective "Bookings" created.')).toBeVisible();

  // Until the planner passes a live evaluation, nobody can ask it for a month.
  await page.getByRole("link", { name: "Calendar", exact: true }).click();
  await page.waitForURL(/\/calendar$/);
  const plans = page.getByRole("region", { name: "Monthly plans" });
  await expect(plans).toContainText("The AI planner drafts a month of entries for a person to approve.");
  await plans.getByRole("link", { name: "All monthly plans" }).click();
  await expect(page.getByRole("heading", { name: "Monthly plans", level: 1 })).toBeVisible();
  await expect(page.getByText("No monthly plans yet")).toBeVisible();
  const ask = page.getByRole("region", { name: "Plan a month" });
  await expect(ask).toContainText("The planner is not active yet");
  await expect(ask.getByRole("button", { name: "Ask the planner" })).toHaveCount(0);

  // A drafted plan waits for a person at the default autonomy (L1).
  const proposed = planDrafted(page, "proposed");
  expect(proposed.status).toBe("proposed");
  await page.getByRole("link", { name: "Back to the calendar" }).click();
  await expect(plans).toContainText("One plan waits for a person to approve or reject.");
  await plans.getByRole("link", { name: `Plan for ${proposed.month}` }).click();
  await expect(page.getByRole("heading", { name: `Plan for ${proposed.month}` })).toBeVisible();
  await expect(page.getByText("Waiting for a person", { exact: true })).toBeVisible();
  await expect(page.getByText("Passed the brand review")).toBeVisible();
  await expect(page.getByText("AI agents only advise here (autonomy level 1), so a person decides.")).toBeVisible();
  const guide = page.getByRole("article", { name: "Item: Monsoon guide" });
  await expect(guide).toContainText("Instagram carousel");
  await expect(guide).toContainText("Serves Bookings");
  await expect(page.getByRole("article", { name: "Item: Monsoon reel" })).toContainText("Instagram reel");

  const decide = page.getByRole("region", { name: "Decide" });
  await decide.getByLabel("Note (optional)").fill("Good mix for the rains");
  await decide.getByRole("button", { name: "Approve and add 2 entries" }).click();
  await expect(page.getByText("On the calendar", { exact: true })).toBeVisible();
  await expect(page.getByText("Approved by a person on")).toBeVisible();
  await expect(page.getByText("Good mix for the rains")).toBeVisible();
  await expect(page.getByRole("region", { name: "Decide" })).toHaveCount(0);
  await guide.getByRole("link", { name: "Open entry" }).click();
  await expect(page.getByRole("heading", { name: "Monsoon guide" })).toBeVisible();
  await expect(page.getByRole("listitem", { name: "Version 1" })).toContainText(
    `Why: From the monthly plan for ${proposed.month}`,
  );

  // Items that still break the rules after a retry: only the clean ones could be added.
  const escalated = planDrafted(page, "escalated");
  expect(escalated.status).toBe("escalated");
  await page.getByRole("link", { name: "Back to the calendar" }).click();
  await page.getByRole("region", { name: "Monthly plans" }).getByRole("link", { name: `Plan for ${escalated.month}` }).click();
  await expect(page.getByText("Needs a person: items break the rules", { exact: true })).toBeVisible();
  await expect(page.getByText("1 of 2 items still break the calendar's rules after a retry")).toBeVisible();
  await expect(page.getByRole("article", { name: "Item: Monsoon letter" })).toContainText("Breaks the rules");
  await expect(page.getByRole("article", { name: "Item: Monsoon letter" })).toContainText("instagram takes post, carousel, reel, story");
  const again = page.getByRole("region", { name: "Decide" });
  await expect(again.getByRole("button", { name: "Add the 1 entry without issues" })).toBeVisible();
  await again.getByText("Reject…").click();
  await again.getByLabel("Why (optional)").fill("Ask again with newsletters off");
  await again.getByRole("button", { name: "Reject plan" }).click();
  await expect(page.getByText("Rejected by a person on")).toBeVisible();

  await page.getByRole("link", { name: "Back to monthly plans" }).click();
  await expect(page.getByRole("article", { name: `Plan for ${escalated.month}` })).toContainText("Rejected");
  await expect(page.getByRole("article", { name: `Plan for ${proposed.month}` })).toContainText("On the calendar");
});
