import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const iso = (d: Date) => d.toISOString().slice(0, 10);
const dayName = (day: string) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" }).format(
    new Date(`${day}T00:00:00Z`),
  );
const monthName = (day: string) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", month: "long", year: "numeric" }).format(new Date(`${day}T00:00:00Z`));

/** Confirms with the dev second factor, which returns to the page that asked. */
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

async function confirmItsYou(page: Page, scope: ReturnType<Page["getByRole"]>) {
  await expect(scope.getByText("Confirm it's you with your second factor, then save again.", { exact: false })).toBeVisible();
  await scope.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
}

/** The planner is a draft until a live evaluation: the test helper does what its workflow does. */
function planDrafted(page: Page): { status: string; month: string } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_monthly_plan", match[1]!, match[2]!, "proposed"], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  const [status, , month] = (out.trim().split("\n").at(-1) ?? "").split(" ");
  return { status: status ?? "", month: monthName(month ?? "") };
}

test("phase 3 exit: research, an opportunity and an approved strategy feed a monthly plan, revised on the calendar", async ({
  browser,
}) => {
  const stamp = Date.now();
  const approverEmail = `exit-approver-${stamp}@example.test`;
  const page = await onboard(browser, `exit-${stamp}@example.test`, `Exit Works ${stamp}`, "Main");

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Bookings");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Bookings" added.')).toBeVisible();
  await openPage(page, "Customer groups");
  await page.waitForURL(/\/audiences$/);
  await page.getByLabel("Name", { exact: true }).fill("Weekend explorers");
  await page.getByLabel("Places").fill("Mumbai, Pune");
  await page.getByRole("button", { name: "Save group" }).click();
  await expect(page.getByText('Customer group "Weekend explorers" saved.')).toBeVisible();

  // 1. Research: a finding needs a dated source.
  await openPage(page, "Research");
  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill("Monsoon travel outlook");
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText('Source "Monsoon travel outlook" added.')).toBeVisible();
  const record = page.getByRole("region", { name: "Record a finding" });
  await record.getByLabel("Topic").fill("Monsoon getaways");
  await record.getByLabel("Finding").fill("Short trips rise in the rains.");
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText("Choose at least one source. A finding cannot be saved without one.")).toBeVisible();
  await record.getByRole("checkbox", { name: /Monsoon travel outlook/ }).check();
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText('Finding recorded under "Monsoon getaways".')).toBeVisible();
  const finding = page.getByRole("article", { name: "Short trips rise in the rains." });
  await expect(finding.getByText(/Reference · Example Research · retrieved \d{1,2} \w{3} \d{4}/)).toBeVisible();

  // 2. Opportunity: scored in code with a breakdown and the methodology's version; accepted.
  await openPage(page, "Ideas");
  const add = page.getByRole("region", { name: "Add an idea" });
  await add.getByLabel("Topic").fill("Monsoon getaway guides");
  await add.getByRole("checkbox", { name: "Bookings" }).check();
  await add.getByRole("button", { name: "Add research, risks and ratings" }).click();
  await add.getByRole("checkbox", { name: "Weekend explorers" }).check();
  await add.getByRole("checkbox", { name: "Short trips rise in the rains. (grade C)" }).check();
  await add.getByLabel("Fits your customers").selectOption("4");
  await add.getByLabel("Effort").selectOption("2");
  await add.getByLabel("Risk", { exact: true }).selectOption("1");
  await add.getByRole("button", { name: "Add idea" }).click();
  await expect(add.getByText(/Added with a score of [\d.]+\./)).toBeVisible();
  const guides = page.getByRole("article", { name: "Monsoon getaway guides" });
  await guides.getByRole("button", { name: "Show details" }).click();
  await expect(guides.getByRole("row", { name: /^Research behind it/ })).toBeVisible();
  await expect(guides.getByRole("row", { name: "Search demand Unavailable: Not measured yet, so it is left out of how much is known." })).toBeVisible();
  await page.getByRole("button", { name: "How the score works" }).click();
  await expect(page.getByText("Scored with version 2 of the scoring rules", { exact: false })).toBeVisible();
  await guides.getByRole("button", { name: "Accept" }).click();
  await expect(guides.getByText("Accepted", { exact: true })).toBeVisible();

  // An approved strategy covers the months ahead; someone other than its author approves it.
  const today = new Date();
  const from = iso(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1)));
  const to = iso(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 7, 0)));
  await openPage(page, "Strategy");
  await page.waitForURL(/\/strategy$/);
  const draft = page.getByRole("region", { name: "New strategy" });
  await draft.getByLabel("From").fill(from);
  await draft.getByLabel("To (included)").fill(to);
  await draft.getByLabel("Title").fill("Monsoon half-year");
  await draft.getByLabel("Summary").fill("Lead with monsoon getaways.");
  await fillThemes(draft, [["Destinations", "60"], ["Travel tips", "40"]]);
  await draft.getByRole("checkbox", { name: "Bookings" }).check();
  await draft.getByRole("button", { name: "Save draft" }).click();
  await expect(draft.getByText('Draft "Monsoon half-year" saved as version 1.')).toBeVisible();
  const period = `Period ${dayName(from)} to ${dayName(to)}`;
  const v1 = page.getByRole("region", { name: period }).getByRole("article", { name: "Version 1" });
  await v1.getByRole("button", { name: "Send for review" }).click();
  await expect(v1.getByText("In review", { exact: true })).toBeVisible();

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
  const theirs = approver.getByRole("region", { name: period }).getByRole("article", { name: "Version 1" });
  await theirs.getByRole("button", { name: "Approve" }).click();
  await expect(theirs.getByText("Approved", { exact: true })).toBeVisible();

  // 3. Monthly plan: drafted from all of it; a person approves it onto the calendar.
  const plan = planDrafted(page);
  expect(plan.status).toBe("proposed");
  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  await page.getByRole("region", { name: "Monthly plans" }).getByRole("link", { name: `Plan for ${plan.month}` }).click();
  const item = page.getByRole("article", { name: "Item: Monsoon guide" });
  await expect(item).toContainText("Serves Bookings");
  await expect(item).toContainText("Theme: Destinations");
  await expect(item).toContainText("Idea: Monsoon getaway guides");
  await page.getByRole("region", { name: "Decide" }).getByRole("button", { name: "Approve and add 2 entries" }).click();
  await expect(page.getByText("On the calendar", { exact: true })).toBeVisible();

  // 4. The calendar keeps every version and who made it.
  await item.getByRole("link", { name: "Open entry" }).click();
  await expect(page.getByRole("heading", { name: "Monsoon guide" })).toBeVisible();
  const change = page.getByRole("region", { name: "Change this entry" });
  await change.getByLabel("Topic").fill("Monsoon weekend guide");
  await change.getByLabel("Why it changes").fill("Name the weekend");
  await change.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("heading", { name: "Monsoon weekend guide" })).toBeVisible();
  await page.getByRole("button", { name: /^Show every change/ }).click();
  await expect(page.getByRole("listitem", { name: "Version 1" })).toContainText(`Why: From the monthly plan for ${plan.month}`);
  const v2 = page.getByRole("listitem", { name: "Version 2" });
  await expect(v2).toContainText("Changed topic · by a person");
  await expect(v2).toContainText("Why: Name the weekend");
});
