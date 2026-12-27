import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, type Browser, type Locator, type Page } from "@playwright/test";

import { freshPage, hydrated, openPage } from "./helpers";

/** A day `days` from now, as the calendar form takes it. */
/**
 * Sends the version on screen for checks. Browser tests run no worker, so the QA team's
 * reading of it (approving waits for every reviewer's verdict) is done by
 * apps/api/tests/e2e_qa_team_reads.py, as the QA team workflow would.
 */
export async function sendForChecks(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Send for checks" }).click();
  await expect(page.getByTestId("qa-check").first()).toBeVisible();
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_qa_team_reads", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  expect(out.trim().split("\n").at(-1) ?? "").toMatch(/^read \d+$/);
}

export function dayFromNow(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** An objective and one planned calendar entry for it. */
export async function planEntry(page: Page, topic: string, placement: string, day: string): Promise<void> {
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "Revenue growth" added.')).toBeVisible();
  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(topic);
  await plan.getByLabel("Day").fill(day);
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: placement });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText(`"${topic}" planned.`)).toBeVisible();
}

/** Invites `email` as a marketer and returns their signed-in page on the same brand. */
export async function marketer(browser: Browser, owner: Page, email: string): Promise<Page> {
  const brand = /^\/o\/[^/]+\/b\/[^/]+/.exec(new URL(owner.url()).pathname);
  if (!brand) throw new Error(`not on a brand page: ${owner.url()}`);
  const brandHome = new URL(`${brand[0]}/home`, owner.url()).toString();
  await openPage(owner, "Team");
  const form = owner.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Role").selectOption("marketer");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(form.getByText(`Invitation for ${email} created.`)).toBeVisible();
  const link = await form.getByLabel("Invitation link").inputValue();
  const page = await freshPage(browser);
  await page.goto(link);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/invitations/**");
  await page.getByRole("button", { name: "Accept and join" }).click();
  await page.waitForURL("**/home");
  await page.goto(brandHome);
  return page;
}

/** What a page shows, for a failure message: a CI run's screenshots cannot be opened from its log. */
async function pageSays(page: Page, part: Locator): Promise<string> {
  const read = (from: Locator) => from.innerText({ timeout: 2_000 }).catch(() => null);
  const text = (await read(part)) ?? (await read(page.locator("body"))) ?? "(nothing could be read)";
  return `URL: ${page.url()}. The page says: ${text.replace(/\s+/g, " ").slice(0, 600)}`;
}

/**
 * Opens `url` as the approver, presses `button` and waits for `done`. The page is loaded in
 * full, and a press before React has hydrated the form sends it as a plain GET (the URL gains
 * `?note=`) that approves nothing. `goto` returns at the load event, which on a slow machine
 * comes before hydration (seen locally with the CPU slowed), so on a busy CI runner the press
 * sometimes got there first and `done` never showed (2026-12-22).
 */
async function approve(owner: Page, url: string, button: string, done: string): Promise<void> {
  await owner.goto(url);
  const press = owner.getByRole("button", { name: button });
  await hydrated(press);
  await press.click();
  await expect(owner.getByText(done)).toBeVisible();
}

/**
 * The short path to an approved adaptation: the writer starts the brief and the master
 * content and adapts it; the owner approves each step. Leaves both pages on the adaptation.
 */
/** ``media``: the titles of stored, licensed image assets the adaptation shows. */
export async function approvedAdaptation(owner: Page, writer: Page, text: string, media: string[] = []): Promise<string> {
  await openPage(writer, "Studio");
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages", { exact: true }).fill("Hill stations are a short flight away");
  const brief = writer.locator("form").filter({ has: writer.getByLabel("Calendar entry") });
  await writer.getByRole("button", { name: "Start brief" }).click();
  // On CI the brief sometimes never opened here (five pull requests and main, 2026-12-22). The
  // likely cause: the panel was still opening and slid the button away from under the press
  // (panel-press.spec.ts). It opens in about 2 s, so if it ever fails again, say after 45 s what
  // the form shows instead of waiting for the test to end with nothing to go on.
  await writer.waitForURL(/\/studio\/briefs\//, { timeout: 45_000 }).catch(async (error: unknown) => {
    throw new Error(`"Start brief" did not open the brief. ${await pageSays(writer, brief)}`, { cause: error });
  });
  await writer.getByRole("button", { name: "Send for review" }).click();
  // In review: the writer may take it back, but only an approver sees Approve.
  await expect(writer.getByRole("button", { name: "Back to draft" })).toBeVisible();
  await approve(owner, writer.url(), "Approve brief", "Approved. The main version can be written now.");

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill("Cool hill towns for the monsoon.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Main message").fill("The hills are a short flight away.");
  await writer.getByLabel("Text", { exact: true }).fill("Hill stations are a short flight away, and cool all monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await sendForChecks(writer);
  await expect(writer.getByTestId("qa-panel").getByTestId("qa-check").first()).toBeVisible();
  await approve(owner, writer.url(), "Approve content", "Approved. Channel versions can be made now.");

  await writer.reload();
  await writer.getByRole("link", { name: "Make a channel version" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  // Wait for the editor to finish loading: typing before then can leave the old text in the field.
  const copy = writer.getByLabel("Text", { exact: true });
  await expect(async () => {
    await copy.fill(text);
    await expect(copy).toHaveValue(text, { timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  for (const title of media) await writer.getByLabel(`Use ${title}`).check();
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await sendForChecks(writer);
  await expect(writer.getByTestId("qa-panel").getByText("Within the format's limits")).toBeVisible();
  const url = writer.url();
  await approve(owner, url, "Approve channel version", "Approved for this channel.");
  return url;
}
