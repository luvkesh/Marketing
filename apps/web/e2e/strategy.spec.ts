import { expect, type Page, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Confirms with the dev second factor, which returns to the page that asked. */
async function confirmItsYou(page: Page, scope: ReturnType<Page["getByRole"]>) {
  await expect(scope.getByText("Confirm it's you with your second factor, then save again.", { exact: false })).toBeVisible();
  await scope.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
}

/** Types the strategy's main themes into its rows (name, share, description), adding rows as needed. */
async function fillThemes(scope: ReturnType<Page["getByRole"]>, themes: [string, string, string?][]) {
  for (const [i, [name, share, description]] of themes.entries()) {
    const n = i + 1;
    if ((await scope.getByLabel(`Theme ${n} name`).count()) === 0) await scope.getByRole("button", { name: "Add a theme" }).click();
    await scope.getByLabel(`Theme ${n} name`).fill(name);
    await scope.getByLabel(`Theme ${n} share of posts in %`).fill(share);
    await scope.getByLabel(`Theme ${n} description`).fill(description ?? "");
  }
}

test("strategy: a draft is reviewed and approved by someone else, then revised with a diff", async ({ browser }) => {
  const stamp = Date.now();
  const approverEmail = `strategy-approver-${stamp}@example.test`;
  const page = await onboard(browser, `strategy-${stamp}@example.test`, `Strategy Works ${stamp}`, "Main");

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Revenue growth" added.')).toBeVisible();

  await openPage(page, "Strategy");
  await page.waitForURL(/\/strategy$/);
  await expect(page.getByText("No strategy yet")).toBeVisible();
  await expect(page.getByText("No approved strategy covers today.")).toBeVisible();

  const add = page.getByRole("region", { name: "New strategy" });
  await add.getByLabel("From").fill("2027-01-01");
  await add.getByLabel("To (included)").fill("2027-03-31");
  await add.getByLabel("Title").fill("Q1 plan");
  await add.getByLabel("Summary").fill("Lead with monsoon planning.\nPublish twice a week.");
  // Shares must total 100.
  await fillThemes(add, [["Destinations", "60"], ["Travel tips", "30"]]);
  await add.getByRole("checkbox", { name: "Revenue growth" }).check();
  await add.getByRole("button", { name: "Save draft" }).click();
  await expect(add.getByText("The theme shares must add up to 100%.")).toBeVisible();
  await fillThemes(add, [["Destinations", "60"], ["Travel tips", "40", "How to plan a trip"]]);
  await add.getByRole("button", { name: "Save draft" }).click();
  await expect(add.getByText('Draft "Q1 plan" saved as version 1.')).toBeVisible();

  const period = page.getByRole("region", { name: "Period 1 Jan 2027 to 31 Mar 2027" });
  const v1 = period.getByRole("article", { name: "Version 1" });
  await expect(v1.getByText("Draft", { exact: true })).toBeVisible();
  await expect(v1.getByRole("row", { name: "Destinations 60%" })).toBeVisible();
  await expect(v1.getByRole("row", { name: "Travel tips 40% How to plan a trip" })).toBeVisible();
  await expect(v1.getByText("Goals: Revenue growth")).toBeVisible();

  await v1.getByRole("button", { name: "Send for review" }).click();
  await expect(v1.getByText("In review", { exact: true })).toBeVisible();
  // Alone on the team, the author may approve their own version only with the tick (ADR-030).
  await expect(v1.getByLabel("I wrote this myself and I'm the only approver")).toBeVisible();

  // An approver joins and approves it.
  await openPage(page, "Team");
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
  await openPage(approver, "Strategy");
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
  await openPage(page, "Strategy");
  await page.waitForURL(/\/strategy$/);
  await expect(v1.getByText("Approved", { exact: true })).toBeVisible();
  await v1.getByRole("button", { name: "Start the next version" }).click();
  await expect(v1.getByText("Version 2 started as a draft.")).toBeVisible();
  await expect(v1.getByRole("button", { name: "Send for review" })).toHaveCount(0);

  const v2 = period.getByRole("article", { name: "Version 2" });
  await expect(v2.getByText("started from version 1", { exact: false })).toBeVisible();
  await v2.getByText("Edit draft").click();
  await v2.getByLabel("Summary").fill("Lead with monsoon planning.\nPublish three times a week.");
  await fillThemes(v2, [["Destinations", "50"], ["Deals", "50"]]);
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
  await openPage(page, "Campaigns");
  await page.waitForURL(/\/campaigns$/);
  await expect(page.getByText("No campaigns yet")).toBeVisible();

  const add = page.getByRole("region", { name: "New campaign" });
  async function addCampaign(name: string, type: string, start: string, end: string, parent?: string) {
    await add.getByLabel("Name", { exact: true }).fill(name);
    await add.getByLabel("Type").selectOption({ label: type });
    await add.getByLabel("Starts").fill(start);
    await add.getByLabel("Ends (included)").fill(end);
    await add.getByLabel("Part of").selectOption(parent ? { label: parent } : { value: "" });
  }
  await addCampaign("Year of travel", "Always on", "2027-01-01", "2027-12-31");
  await add.getByRole("button", { name: "Description, goals, numbers and strategy" }).click();
  await add.getByRole("checkbox", { name: "Sales for each unit spent on ads", exact: true }).check();
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText('Campaign "Year of travel" added.')).toBeVisible();

  await addCampaign("Monsoon getaways", "Seasonal", "2027-06-01", "2027-09-30", "Year of travel");
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText('Campaign "Monsoon getaways" added.')).toBeVisible();

  await addCampaign("Late flight", "Promotion", "2027-09-01", "2027-10-15", "— Monsoon getaways");
  await add.getByRole("button", { name: "Add campaign" }).click();
  await expect(add.getByText("A sub-campaign must run inside 1 Jun 2027 to 30 Sept 2027, the dates of Monsoon getaways.")).toBeVisible();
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
  await expect(year.getByRole("definition").filter({ hasText: "Sales for each unit spent on ads" })).toBeVisible();
  await expect(monsoon.getByText("part of Year of travel", { exact: false })).toBeVisible();

  // Started top-down.
  await monsoon.getByRole("button", { name: "Start" }).click();
  await expect(monsoon.getByText("Start the parent campaign first.")).toBeVisible();
  await year.getByRole("button", { name: "Start" }).click();
  await expect(year.getByText("Running", { exact: true })).toBeVisible();
  await monsoon.getByRole("button", { name: "Start" }).click();
  await expect(monsoon.getByText("Running", { exact: true })).toBeVisible();

  // On hold needs a reason; finished bottom-up.
  await monsoon.getByText("Put on hold…").click();
  await monsoon.getByLabel("Why it is on hold").fill("Waiting for the new fares");
  await monsoon.getByRole("button", { name: "Put on hold", exact: true }).click();
  await expect(monsoon.getByText("On hold", { exact: true })).toBeVisible();
  await expect(monsoon.getByText("Why: Waiting for the new fares")).toBeVisible();
  await year.getByText("Cancel…").click();
  await year.getByLabel("Why it is cancelled").fill("Budget moved");
  await year.getByRole("button", { name: "Cancel campaign", exact: true }).click();
  await expect(year.getByText("Finish or cancel its sub-campaigns first.")).toBeVisible();

  await flight.getByText("Cancel…").click();
  await flight.getByLabel("Why it is cancelled").fill("Folded into the monsoon flight");
  await flight.getByRole("button", { name: "Cancel campaign", exact: true }).click();
  // The tile leaves the list; the page says what happened.
  await expect(page.getByRole("status").getByText('"Late flight" is cancelled. It is under Finished.', { exact: false })).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(2);

  await monsoon.getByText("Edit").click();
  await monsoon.getByLabel("Name", { exact: true }).fill("Monsoon getaways 2027");
  await monsoon.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("article", { name: "Monsoon getaways 2027" })).toBeVisible();

  await page.getByRole("link", { name: "Finished" }).click();
  await page.waitForURL(/view=finished/);
  const cancelled = page.getByRole("article", { name: "Late flight" });
  await expect(cancelled.getByText("Cancelled", { exact: true })).toBeVisible();
  await expect(cancelled.getByText("Why: Folded into the monsoon flight")).toBeVisible();
  await expect(cancelled.getByText("Edit")).toHaveCount(0);
});
