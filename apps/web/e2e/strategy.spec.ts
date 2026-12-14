import { expect, type Page, test } from "@playwright/test";

import { onboard } from "./helpers";

/** Confirms with the dev second factor, which returns to the page that asked. */
async function confirmItsYou(page: Page, scope: ReturnType<Page["getByRole"]>) {
  await expect(scope.getByText("Confirm it's you with your second factor, then save again.", { exact: false })).toBeVisible();
  await scope.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
}

test("strategy: a draft is reviewed and approved by someone else, then revised with a diff", async ({ browser }) => {
  const stamp = Date.now();
  const approverEmail = `strategy-approver-${stamp}@example.test`;
  const page = await onboard(browser, `strategy-${stamp}@example.test`, `Strategy Works ${stamp}`, "Main");

  await page.getByRole("link", { name: "Objectives", exact: true }).click();
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Create objective" }).click();
  await expect(page.getByText('Objective "Revenue growth" created.')).toBeVisible();

  await page.getByRole("link", { name: "Strategy", exact: true }).click();
  await page.waitForURL(/\/strategy$/);
  await expect(page.getByText("No strategy yet")).toBeVisible();
  await expect(page.getByText("No approved strategy covers today.")).toBeVisible();

  const add = page.getByRole("region", { name: "New strategy" });
  await add.getByLabel("From").fill("2027-01-01");
  await add.getByLabel("To (included)").fill("2027-03-31");
  await add.getByLabel("Title").fill("Q1 plan");
  await add.getByLabel("Summary").fill("Lead with monsoon planning.\nPublish twice a week.");
  // Shares must total 100.
  await add.getByLabel("Content pillars").fill("Destinations | 60\nTravel tips | 30");
  await add.getByRole("checkbox", { name: "Revenue growth" }).check();
  await add.getByRole("button", { name: "Save draft" }).click();
  await expect(add.getByText("The pillar shares must add up to 100%.")).toBeVisible();
  await add.getByLabel("Content pillars").fill("Destinations | 60\nTravel tips | 40 | How to plan a trip");
  await add.getByRole("button", { name: "Save draft" }).click();
  await expect(add.getByText('Draft "Q1 plan" saved as version 1.')).toBeVisible();

  const period = page.getByRole("region", { name: "Period 1 Jan 2027 to 31 Mar 2027" });
  const v1 = period.getByRole("article", { name: "Version 1" });
  await expect(v1.getByText("Draft", { exact: true })).toBeVisible();
  await expect(v1.getByRole("row", { name: "Destinations 60%" })).toBeVisible();
  await expect(v1.getByRole("row", { name: "Travel tips 40% How to plan a trip" })).toBeVisible();
  await expect(v1.getByText("Objectives: Revenue growth")).toBeVisible();

  await v1.getByRole("button", { name: "Send for review" }).click();
  await expect(v1.getByText("In review", { exact: true })).toBeVisible();
  // The author cannot approve their own version (creator ≠ final reviewer).
  await v1.getByRole("button", { name: "Approve" }).click();
  await expect(v1.getByText("You wrote this version, so someone else must approve it.")).toBeVisible();

  // An approver joins and approves it.
  await page.getByRole("link", { name: "Team", exact: true }).click();
  await page.waitForURL(/\/team$/);
  const invite = page.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(approverEmail);
  await invite.getByLabel("Role").selectOption("approver");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await confirmItsYou(page, invite);
  await page.waitForURL(/\/team$/);
  await invite.getByLabel("Email").fill(approverEmail);
  await invite.getByLabel("Role").selectOption("approver");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await expect(invite.getByText(`Invitation for ${approverEmail} created.`)).toBeVisible();
  const link = await invite.getByLabel("Invitation link").inputValue();

  const approver = await (await browser.newContext()).newPage();
  await approver.goto(link);
  await approver.getByLabel("Email").fill(approverEmail);
  await approver.getByRole("button", { name: "Sign in" }).click();
  await approver.waitForURL("**/invitations/**");
  await approver.getByRole("button", { name: "Accept and join" }).click();
  await approver.waitForURL("**/home");
  await approver.getByRole("link", { name: "Strategy", exact: true }).click();
  await approver.waitForURL(/\/strategy$/);
  const theirs = approver
    .getByRole("region", { name: "Period 1 Jan 2027 to 31 Mar 2027" })
    .getByRole("article", { name: "Version 1" });
  await theirs.getByLabel("Note (optional)").fill("Agreed in the planning review.");
  await theirs.getByRole("button", { name: "Approve" }).click();
  // The card re-renders as approved, so the approve form (and its message) is gone.
  await expect(theirs.getByText("Approved", { exact: true })).toBeVisible();
  await expect(theirs.getByText("Review note: Agreed in the planning review.")).toBeVisible();

  // The next version starts from the approved one; the approved one stays as it was.
  await page.getByRole("link", { name: "Strategy", exact: true }).click();
  await page.waitForURL(/\/strategy$/);
  await expect(v1.getByText("Approved", { exact: true })).toBeVisible();
  await v1.getByRole("button", { name: "Start the next version" }).click();
  await expect(v1.getByText("Version 2 started as a draft.")).toBeVisible();
  await expect(v1.getByRole("button", { name: "Send for review" })).toHaveCount(0);

  const v2 = period.getByRole("article", { name: "Version 2" });
  await expect(v2.getByText("started from version 1", { exact: false })).toBeVisible();
  await v2.getByText("Edit draft").click();
  await v2.getByLabel("Summary").fill("Lead with monsoon planning.\nPublish three times a week.");
  await v2.getByLabel("Content pillars").fill("Destinations | 50\nDeals | 50");
  await v2.getByRole("button", { name: "Save draft" }).click();
  await expect(v2.getByText("Draft saved.")).toBeVisible();
  await v2.getByText("Changes from version 1").click();
  await expect(v2.getByRole("deletion").filter({ hasText: "Publish twice a week." })).toBeVisible();
  await expect(v2.getByRole("insertion").filter({ hasText: "Publish three times a week." })).toBeVisible();
  await expect(v2.getByRole("insertion").filter({ hasText: "Added Deals (50%)" })).toBeVisible();
  await expect(v2.getByRole("deletion").filter({ hasText: "Removed Travel tips (40%)" })).toBeVisible();
  await expect(v2.getByText("Changed Destinations (60%) → Destinations (50%)")).toBeVisible();
  await expect(v1.getByRole("row", { name: "Destinations 60%" })).toBeVisible();
});

test("campaigns: a tree inside its parent's dates, started top-down and finished bottom-up", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `campaigns-${stamp}@example.test`, "Campaign Works", "Main");
  await page.getByRole("link", { name: "Campaigns", exact: true }).click();
  await page.waitForURL(/\/campaigns$/);
  await expect(page.getByText("No campaigns yet")).toBeVisible();

  const add = page.getByRole("region", { name: "New campaign" });
  async function addCampaign(name: string, type: string, start: string, end: string, parent?: string) {
    await add.getByLabel("Name").fill(name);
    await add.getByLabel("Type").selectOption({ label: type });
    await add.getByLabel("Starts").fill(start);
    await add.getByLabel("Ends (included)").fill(end);
    await add.getByLabel("Part of").selectOption(parent ? { label: parent } : { value: "" });
  }
  await addCampaign("Year of travel", "Always on", "2027-01-01", "2027-12-31");
  await add.getByRole("checkbox", { name: "Return on ad spend (attributed)" }).check();
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText('Campaign "Year of travel" added.')).toBeVisible();

  await addCampaign("Monsoon getaways", "Seasonal", "2027-06-01", "2027-09-30", "Year of travel");
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText('Campaign "Monsoon getaways" added.')).toBeVisible();

  await addCampaign("Late flight", "Promotion", "2027-09-01", "2027-10-15", "— Monsoon getaways");
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText("A sub-campaign must run inside its parent's dates.")).toBeVisible();
  await add.getByLabel("Ends (included)").fill("2027-09-30");
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText('Campaign "Late flight" added.')).toBeVisible();

  await expect(page.getByRole("article")).toHaveCount(3);
  await expect(page.getByRole("article").nth(0)).toHaveAccessibleName("Year of travel");
  await expect(page.getByRole("article").nth(2)).toHaveAccessibleName("Late flight");
  const year = page.getByRole("article", { name: "Year of travel" });
  const monsoon = page.getByRole("article", { name: "Monsoon getaways" });
  const flight = page.getByRole("article", { name: "Late flight" });
  await expect(year.getByText("Always on · 1 Jan 2027 to 31 Dec 2027")).toBeVisible();
  await expect(year.getByRole("definition").filter({ hasText: "Return on ad spend (attributed)" })).toBeVisible();
  await expect(monsoon.getByText("part of Year of travel", { exact: false })).toBeVisible();

  // Started top-down.
  await monsoon.getByRole("button", { name: "Start" }).click();
  await expect(monsoon.getByText("Start the parent campaign first.")).toBeVisible();
  await year.getByRole("button", { name: "Start" }).click();
  await expect(year.getByText("Active", { exact: true })).toBeVisible();
  await monsoon.getByRole("button", { name: "Start" }).click();
  await expect(monsoon.getByText("Active", { exact: true })).toBeVisible();

  // On hold needs a reason; finished bottom-up.
  await monsoon.getByText("Put on hold…").click();
  await monsoon.getByLabel("Why it is on hold").fill("Waiting for the new fares");
  await monsoon.getByRole("button", { name: "Put on hold" }).click();
  await expect(monsoon.getByText("On hold", { exact: true })).toBeVisible();
  await expect(monsoon.getByText("Why: Waiting for the new fares")).toBeVisible();
  await year.getByText("Cancel…").click();
  await year.getByLabel("Why it is cancelled").fill("Budget moved");
  await year.getByRole("button", { name: "Cancel" }).click();
  await expect(year.getByText("Finish or cancel its sub-campaigns first.")).toBeVisible();

  await flight.getByText("Cancel…").click();
  await flight.getByLabel("Why it is cancelled").fill("Folded into the monsoon flight");
  await flight.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("article")).toHaveCount(2);

  await monsoon.getByText("Edit").click();
  await monsoon.getByLabel("Name").fill("Monsoon getaways 2027");
  await monsoon.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("article", { name: "Monsoon getaways 2027" })).toBeVisible();

  await page.getByRole("link", { name: "Finished" }).click();
  await page.waitForURL(/view=finished/);
  const cancelled = page.getByRole("article", { name: "Late flight" });
  await expect(cancelled.getByText("Cancelled", { exact: true })).toBeVisible();
  await expect(cancelled.getByText("Why: Folded into the monsoon flight")).toBeVisible();
  await expect(cancelled.getByText("Edit")).toHaveCount(0);
});
