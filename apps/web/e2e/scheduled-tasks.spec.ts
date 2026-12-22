import { expect, type Page, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Opens the "New scheduled task" panel and returns it. */
async function newTask(page: Page) {
  await page.getByRole("button", { name: "New scheduled task" }).click();
  const panel = page.getByRole("dialog", { name: "New scheduled task" });
  await expect(panel).toBeVisible();
  return panel;
}

test("scheduled tasks: a weekly results summary runs now, saves its report, pauses, resumes and is removed", async ({
  browser,
}) => {
  const stamp = Date.now();
  const page = await onboard(browser, `schedules-${stamp}@example.test`, `Schedule Works ${stamp}`, "Main");
  await openPage(page, "Scheduled tasks");
  await page.waitForURL(/\/schedules$/);
  await expect(page.getByRole("heading", { level: 1, name: "Scheduled tasks" })).toBeVisible();
  await expect(page.getByText("No scheduled tasks yet")).toBeVisible();
  await expect(page.getByText("0 of 20 active")).toBeVisible();

  // Three plain choices first; an owner may set up all three.
  const panel = await newTask(page);
  const choices = panel.getByRole("list", { name: "What to schedule" });
  await expect(choices.getByRole("button")).toHaveText([
    /^Get a results summary/,
    /^Check for rising searches/,
    /^Ask research a question on a schedule/,
  ]);
  await choices.getByRole("button", { name: /^Get a results summary/ }).click();

  // Only the schedule and the summary's own options: every Monday at 09:00 in the brand's time zone to start.
  await expect(panel.getByLabel("Question")).toHaveCount(0);
  await expect(panel.getByRole("radio", { name: "Every week" })).toBeChecked();
  await expect(panel.getByLabel("Time zone")).toHaveValue("Asia/Kolkata");
  await expect(panel.getByText("It will run every Monday at 09:00 (Kolkata time).")).toBeVisible();
  await panel.getByText("Every month", { exact: true }).click();
  await panel.getByLabel("On day", { exact: true }).selectOption("15");
  await expect(panel.getByText("It will run on day 15 of every month at 09:00 (Kolkata time).")).toBeVisible();
  await panel.getByText("Every week", { exact: true }).click();
  await panel.getByLabel("On", { exact: true }).selectOption({ label: "Tuesday" });
  await panel.getByLabel("At", { exact: true }).selectOption("08:30");
  await expect(panel.getByText("It will run every Tuesday at 08:30 (Kolkata time).")).toBeVisible();

  // The numbers wait under "More options"; what was ticked is kept when it folds away again.
  await expect(panel.getByLabel("Times shown", { exact: true })).toHaveCount(0);
  await panel.getByRole("button", { name: "More options" }).click();
  await panel.getByLabel("Times shown", { exact: true }).check();
  await panel.getByLabel("Visits where people did something", { exact: true }).check();
  await expect(panel.getByText("2 of 12 chosen.", { exact: false })).toBeVisible();
  await panel.getByRole("button", { name: "Fewer options" }).click();
  await panel.getByRole("button", { name: "Schedule it" }).click();
  // The form gives way to what was scheduled.
  await expect(panel.getByRole("button", { name: "Set up another" })).toBeVisible();
  await expect(panel.getByText("Scheduled: “Weekly results report” runs every Tuesday at 08:30 (Kolkata time).")).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).first().click();
  await expect(panel).toBeHidden();

  // Listed with its schedule in words, active, not run yet.
  const card = page.getByRole("article", { name: "Weekly results report" });
  await expect(card.getByText("Runs every Tuesday at 08:30 (Kolkata time)")).toBeVisible();
  await expect(card.getByText("Active", { exact: true })).toBeVisible();
  await expect(card.getByText(/^Next run Tue \d{1,2} \w{3,4} \d{4}, 08:30 \(Kolkata time\)$/)).toBeVisible();
  await expect(card.getByText("Not run yet.")).toBeVisible();
  await expect(page.getByText("1 of 20 active")).toBeVisible();

  // Run it now: no live numbers yet, so both are unavailable, never zero.
  await card.getByRole("button", { name: "Run now" }).click();
  const last = card.getByRole("group", { name: "Last run" });
  await expect(last.getByText("Done", { exact: true })).toBeVisible();
  await expect(last.getByText(/^Saved the results report for .+ \(2 numbers, 2 unavailable\)\.$/)).toBeVisible();
  await last.getByRole("link", { name: "Open the report" }).click();
  await page.waitForURL(/\/reports\/[0-9a-f-]{36}$/);
  await expect(
    page.getByRole("heading", { level: 1, name: /^Weekly results report: \d{1,2} \w+ \d{4} to \d{1,2} \w+ \d{4}$/ }),
  ).toBeVisible();
  await expect(page.getByText("2 of 2 unavailable, not zero")).toBeVisible();
  const numbers = page.getByRole("list", { name: "Numbers" });
  await expect(numbers.getByRole("listitem")).toHaveCount(2);
  for (const name of ["Times shown", "Visits where people did something"]) {
    const kpi = numbers.getByRole("group", { name });
    await expect(kpi.getByText("—")).toBeVisible();
    await expect(kpi.getByText(/^Unavailable, not zero\. .+/)).toBeVisible();
    await expect(kpi.getByText("Demo data")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "Show report details" }).click();
  await expect(page.getByRole("link", { name: "Weekly results report", exact: true })).toBeVisible();

  // Saved reports lists it.
  await openPage(page, "Saved reports");
  await page.waitForURL(/\/reports$/);
  const saved = page.getByRole("list", { name: "Saved reports" });
  await expect(saved.getByRole("listitem")).toHaveCount(1);
  await expect(saved.getByText(/^2 numbers, 2 unavailable · from Weekly results report · saved /)).toBeVisible();

  // Pause and resume.
  await openPage(page, "Scheduled tasks");
  await page.waitForURL(/\/schedules$/);
  await card.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(card.getByText("Paused", { exact: true })).toBeVisible();
  await expect(card.getByText("Paused, so it does not run on its schedule")).toBeVisible();
  await expect(card.getByText("Paused from the Scheduled tasks page.")).toBeVisible();
  await expect(card.getByText(/^Next run /)).toHaveCount(0);
  await expect(page.getByText("0 of 20 active")).toBeVisible();
  await card.getByRole("button", { name: "Resume", exact: true }).click();
  await expect(card.getByText("Active", { exact: true })).toBeVisible();
  await expect(card.getByText(/^Next run Tue \d{1,2} \w{3,4} \d{4}, 08:30 \(Kolkata time\)$/)).toBeVisible();

  // Edit: the same form, filled in; the task and its runs stay, its name follows what it does.
  await card.getByRole("button", { name: "Edit Weekly results report" }).click();
  const edit = page.getByRole("dialog", { name: "Edit scheduled task" });
  await expect(edit.getByLabel("At", { exact: true })).toHaveValue("08:30");
  await expect(edit.getByLabel("On", { exact: true })).toHaveValue("2");
  await edit.getByLabel("At", { exact: true }).selectOption("10:00");
  await expect(edit.getByText("It will run every Tuesday at 10:00 (Kolkata time).")).toBeVisible();
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(edit.getByText("Saved: “Weekly results report” runs every Tuesday at 10:00 (Kolkata time).")).toBeVisible();
  await edit.getByRole("button", { name: "Close" }).first().click();
  await expect(card.getByText("Runs every Tuesday at 10:00 (Kolkata time)")).toBeVisible();

  // Past runs wait behind one click.
  await card.getByRole("button", { name: "Show details and past runs" }).click();
  const runs = card.getByRole("list", { name: "Past runs of Weekly results report" });
  await expect(runs.getByRole("listitem")).toHaveCount(1);
  await expect(runs.getByText("Started with Run now")).toBeVisible();
  await expect(card.getByText("Times shown, Visits where people did something")).toBeVisible();
  await expect(card.getByText("You, with your permissions when it runs")).toBeVisible();

  // Removing asks first; "Keep it" steps back; the report stays.
  await card.getByRole("button", { name: "Remove", exact: true }).click();
  const confirm = card.getByRole("group", { name: "Remove" });
  await expect(confirm.getByText("Remove “Weekly results report”? It will not run again. Its past runs and reports stay.")).toBeVisible();
  await confirm.getByRole("button", { name: "Keep it" }).click();
  await expect(card.getByRole("button", { name: "Yes, remove it" })).toHaveCount(0);
  await card.getByRole("button", { name: "Remove", exact: true }).click();
  await card.getByRole("button", { name: "Yes, remove it" }).click();
  await expect(page.getByRole("article", { name: "Weekly results report" })).toHaveCount(0);
  await expect(page.getByText("No scheduled tasks yet")).toBeVisible();
  await openPage(page, "Saved reports");
  await expect(page.getByRole("list", { name: "Saved reports" }).getByText(/· from a removed task ·/)).toBeVisible();
});

test("scheduled tasks: a viewer sees every task but sets up only what their role allows", async ({ browser }) => {
  const stamp = Date.now();
  const viewerEmail = `schedules-viewer-${stamp}@example.test`;
  const owner = await onboard(browser, `schedules-owner-${stamp}@example.test`, `Schedule Roles ${stamp}`, "Main");
  await openPage(owner, "Scheduled tasks");
  await owner.waitForURL(/\/schedules$/);
  const panel = await newTask(owner);
  await panel.getByRole("button", { name: /^Check for rising searches/ }).click();
  // Honest about what it needs: no Search Console account yet.
  await expect(panel.getByText("No Google search account is connected yet")).toBeVisible();
  await panel.getByRole("button", { name: "Schedule it" }).click();
  await expect(panel.getByRole("button", { name: "Set up another" })).toBeVisible();
  await expect(panel.getByText("Scheduled: “Trend check” runs every Monday at 09:00 (Kolkata time).")).toBeVisible();
  await panel.getByRole("button", { name: "Close" }).first().click();
  const theirs = owner.getByRole("article", { name: "Trend check" });
  await expect(theirs.getByRole("button", { name: "Run now" })).toBeVisible();

  // A viewer joins.
  await openPage(owner, "Team");
  await owner.waitForURL(/\/team$/);
  const invite = owner.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(viewerEmail);
  await invite.getByLabel("Role").selectOption("viewer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await expect(invite.getByText(`Invitation for ${viewerEmail} created.`)).toBeVisible();
  const link = await invite.getByLabel("Invitation link").inputValue();
  const viewer = await (await browser.newContext()).newPage();
  await viewer.goto(link);
  await viewer.getByLabel("Email").fill(viewerEmail);
  await viewer.getByRole("button", { name: "Sign in" }).click();
  await viewer.waitForURL("**/invitations/**");
  await viewer.getByRole("button", { name: "Accept and join" }).click();
  await viewer.waitForURL("**/home");

  // The trend check needs permission to change research, which a viewer does not have.
  await openPage(viewer, "Scheduled tasks");
  await viewer.waitForURL(/\/schedules$/);
  const seen = viewer.getByRole("article", { name: "Trend check" });
  await expect(seen.getByText("Runs every Monday at 09:00 (Kolkata time)")).toBeVisible();
  await expect(seen.getByText("Your role can’t change this task: it needs permission to change research and knowledge.")).toBeVisible();
  for (const name of ["Run now", "Pause", "Remove"]) {
    await expect(seen.getByRole("button", { name, exact: true })).toHaveCount(0);
  }
  await seen.getByRole("button", { name: "Show details and past runs" }).click();
  await expect(seen.getByText(`schedules-owner-${stamp}@example.test, with their permissions when it runs`)).toBeVisible();

  // Viewers may see results, so a results summary is the one thing they can set up.
  const theirPanel = await newTask(viewer);
  await expect(theirPanel.getByRole("list", { name: "What to schedule" }).getByRole("button")).toHaveText([
    /^Get a results summary/,
  ]);
});
