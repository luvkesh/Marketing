import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("calendar: plan entries linked to an objective and a KPI, see them in every view, and keep each change", async ({
  browser,
}) => {
  const stamp = Date.now();
  const page = await onboard(browser, `calendar-${stamp}@example.test`, "Calendar Works", "Main");

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Revenue growth" added.')).toBeVisible();

  await openPage(page, "Campaigns");
  await page.waitForURL(/\/campaigns$/);
  const campaign = page.getByRole("region", { name: "New campaign" });
  await campaign.getByLabel("Name", { exact: true }).fill("Monsoon");
  await campaign.getByLabel("Starts").fill("2027-01-01");
  await campaign.getByLabel("Ends (included)").fill("2027-01-31");
  await campaign.getByRole("button", { name: "Add campaign" }).click();
  await expect(campaign.getByText('Campaign "Monsoon" added.')).toBeVisible();

  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  await page.goto(`${page.url()}?date=2027-01-01`);
  await expect(page.getByRole("heading", { name: "January 2027" })).toBeVisible();
  // An empty month says so instead of showing a bare grid.
  await expect(page.getByTestId("empty-period")).toContainText("Nothing is planned for this month.");

  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill("Hill-station guide");
  await plan.getByLabel("Day").fill("2027-01-05");
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: "Instagram carousel" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByRole("button", { name: "Brief, campaign, theme, customer group and idea" }).click();
  await plan.getByLabel("Campaign").selectOption({ label: "Monsoon (1 Jan 2027 to 31 Jan 2027)" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText('"Hill-station guide" planned.')).toBeVisible();

  // Links must fit: the day has to be inside the campaign's dates.
  await plan.getByLabel("Topic").fill("Visa explainer");
  await plan.getByLabel("Day").fill("2027-02-10");
  await plan.getByLabel("Time").fill("18:30");
  await plan.getByLabel("Channel and format").selectOption({ label: "YouTube short" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByLabel("Campaign").selectOption({ label: "Monsoon (1 Jan 2027 to 31 Jan 2027)" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText("The day is outside the campaign's dates.")).toBeVisible();
  await plan.getByLabel("Day").fill("2027-01-07");
  await plan.getByLabel("Campaign").selectOption({ label: "None" });
  await plan.getByLabel("Status").selectOption("idea");
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText('"Visa explainer" added as an idea.')).toBeVisible();

  // Month: each day is a cell; each entry a link that says when, where and what.
  const fifth = page.getByRole("cell", { name: "5 Jan 2027, 1 entry" });
  await expect(fifth.getByRole("link", { name: "10:00 Hill-station guide, Instagram carousel, Planned" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "7 Jan 2027, 1 entry" })).toContainText("Visa explainer");

  // Drag an entry to another day: it keeps its time, and the page says where it went.
  const visa = page.getByRole("link", { name: "18:30 Visa explainer, YouTube short, Idea" });
  await visa.dragTo(page.getByRole("cell", { name: "8 Jan 2027", exact: true }));
  await expect(page.getByText('"Visa explainer" moved to 8 Jan 2027.')).toBeVisible();
  await expect(page.getByRole("cell", { name: "8 Jan 2027, 1 entry" })).toContainText("Visa explainer");
  await visa.dragTo(page.getByRole("cell", { name: "7 Jan 2027", exact: true }));
  await expect(page.getByText('"Visa explainer" moved to 7 Jan 2027.')).toBeVisible();

  // Each channel has a colour, and its button hides or shows that channel's entries.
  const channels = page.getByRole("group", { name: "Channels shown" });
  await channels.getByRole("button", { name: "YouTube" }).click();
  await expect(visa).toBeHidden();
  await expect(fifth.getByRole("link", { name: /Hill-station guide/ })).toBeVisible();
  await channels.getByRole("button", { name: "YouTube" }).click();
  await expect(visa).toBeVisible();

  // On a phone the days show dots, and the chosen day's entries are listed under the grid.
  await page.setViewportSize({ width: 390, height: 800 });
  await page.getByRole("button", { name: "Show 5 Jan 2027, 1 entry" }).click();
  await expect(
    page.getByRole("region", { name: "Entries on 5 Jan 2027" }).getByRole("link", { name: /Hill-station guide/ }),
  ).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 720 });

  // Week, reached with the keyboard.
  await page.getByRole("link", { name: "Week", exact: true }).focus();
  await page.keyboard.press("Enter");
  await page.waitForURL(/view=week/);
  await expect(page.getByRole("heading", { name: "Week of 28 Dec 2026" })).toBeVisible();
  await page.getByRole("link", { name: "Next week" }).click();
  await expect(page.getByRole("heading", { name: "Week of 4 Jan 2027" })).toBeVisible();
  await expect(page.getByRole("region", { name: "5 Jan 2027" }).getByText("Planned", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "List", exact: true }).click();
  await page.waitForURL(/view=list/);
  const row = page.getByRole("row", { name: /Hill-station guide/ });
  await expect(row).toContainText("Revenue growth");
  await expect(row).toContainText("Sales for each unit spent on ads");
  await expect(row).toContainText("Monsoon");

  // Board: moving is a button, no dragging needed. In production and Ready follow the work
  // in the Studio by themselves, so the board offers no button that only flips to them.
  await page.getByRole("link", { name: "Board", exact: true }).click();
  await page.waitForURL(/view=kanban/);
  const planned = page.getByRole("region", { name: "Planned (1)" });
  const card = planned.getByRole("article", { name: "Hill-station guide" });
  await expect(card.getByRole("button", { name: "Start production" })).toHaveCount(0);
  await card.getByRole("button", { name: "Back to idea" }).click();
  const making = page.getByRole("region", { name: "Idea (2)" });
  await expect(making.getByRole("article", { name: "Hill-station guide" })).toBeVisible();
  await expect(making).toContainText("Visa explainer");

  // The entry's page: change with a reason, cancel with a reason, and the history keeps both.
  await making.getByRole("link", { name: "Hill-station guide" }).click();
  await expect(page.getByRole("heading", { name: "Hill-station guide" })).toBeVisible();
  const change = page.getByRole("region", { name: "Change this entry" });
  await change.getByLabel("Time").fill("18:00");
  await change.getByLabel("Why it changes").fill("Evening reach is higher");
  await change.getByRole("button", { name: "Save changes" }).click();
  await expect(change.getByText("Saved as version 3.")).toBeVisible();
  await page.getByRole("button", { name: /^Show every change/ }).click();
  const v3 = page.getByRole("listitem", { name: "Version 3" });
  await expect(v3).toContainText("Changed time · by you");
  await expect(v3).toContainText("Why: Evening reach is higher");
  await expect(v3).toContainText("Time: 5 Jan 2027, 10:00 → 5 Jan 2027, 18:00");
  await expect(page.getByRole("listitem", { name: "Version 2" })).toContainText("Moved from Planned to Idea");

  await page.getByText("Cancel…").click();
  await page.getByLabel("Why it is cancelled").fill("Roads closed by landslides");
  await page.getByRole("button", { name: "Cancel entry" }).click();
  const v4 = page.getByRole("listitem", { name: "Version 4" });
  await expect(v4).toContainText("Moved from Idea to Cancelled");
  await expect(v4).toContainText("Why: Roads closed by landslides");
  await expect(page.getByText("A cancelled entry cannot be edited. Restore it as an idea first.")).toBeVisible();

  // Timeline: the campaign across the quarter; cancelled entries do not count.
  await page.getByRole("link", { name: "Back to the calendar" }).click();
  await page.getByRole("link", { name: "Timeline", exact: true }).click();
  await page.waitForURL(/view=timeline/);
  await expect(page.getByRole("heading", { name: "January to March 2027" })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Monsoon" })).toContainText("0 entries this quarter");
  await expect(page.getByText("1 entry this quarter outside any campaign.")).toBeVisible();

  // A month with nothing in it points at the next entry; the cancelled one is skipped.
  await page.goto(page.url().replace(/\?.*$/, "?date=2026-12-01"));
  await expect(page.getByTestId("empty-period").getByRole("link")).toHaveText("Visa explainer on 7 Jan 2027");
});
