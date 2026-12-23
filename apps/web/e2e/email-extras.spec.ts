import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/** Runs the queued campaigns (or, with `tests`, test sends) as the workflows would. */
function sendQueued(page: Page, tests = false): Record<string, unknown> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const args = ["run", "python", "-m", "tests.e2e_send_email", match[1]!, match[2]!, ...(tests ? ["--tests"] : [])];
  const out = execFileSync("uv", args, { cwd: path.join(__dirname, "..", "..", "api"), encoding: "utf8" });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, unknown>;
}

/** Screenshots for the pull request, only when asked for (MOS_E2E_SHOTS=<folder>). */
async function shot(page: Page, name: string): Promise<void> {
  const folder = process.env.MOS_E2E_SHOTS;
  if (!folder) return;
  // A window as tall as the page, so the fixed bars stay in place on the picture.
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  const before = page.viewportSize();
  await page.setViewportSize({ width: 1280, height: Math.min(height, 4000) });
  await page.screenshot({ path: path.join(folder, `${name}.png`) });
  if (before) await page.setViewportSize(before);
}

/** The datetime-local value for tomorrow at 10:00. */
function tomorrowAtTen(): string {
  return `${dayFromNow(1)}T10:00`;
}

test("email extras: a test to yourself, two subject lines and a set send time", async ({ browser }) => {
  test.setTimeout(90_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `extras-${stamp}@example.test`, "Extras Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated email" });
  await owner.getByLabel("Display name").fill("Newsletter");
  await owner.getByLabel("Account ID").fill(`news-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Newsletter" connected\./)).toBeVisible();

  await openPage(owner, "Contacts");
  await owner.waitForURL(/\/contacts$/);
  await hydrated(owner.getByRole("button", { name: "Import a file" }));
  await owner.getByRole("button", { name: "Import a file" }).click();
  const file = owner.getByRole("dialog", { name: "Import a CSV file" });
  const rows = ["asha", "ravi", "meera", "kabir"].map((n) => `${n}@example.test,2026-12-01,Fares page box,2026-12`);
  await file.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "contacts.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(`email,email_opt_in_at,consent_evidence,notice_version\n${rows.join("\n")}\n`),
  });
  await file.getByLabel("Sample contacts, for trying the simulated email provider").check();
  await file.getByRole("button", { name: "Import" }).click();
  await expect(file.getByText("Imported 4 rows.")).toBeVisible();
  await owner.reload();

  await planEntry(owner, "Monsoon newsletter", "Email newsletter", dayFromNow(30));
  const writerEmail = `writer-${stamp}@example.test`;
  const writer = await marketer(browser, owner, writerEmail);
  await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city, from 2,499 rupees.");

  // A campaign with a second subject line.
  await openPage(writer, "Email");
  const form = writer.getByRole("region", { name: "Write a campaign" });
  await form.getByLabel("Name", { exact: true }).fill("Monsoon newsletter");
  await form.getByText("Test two subject lines").click();
  await form.getByLabel("Second subject line (optional)").fill("Rain, hills and fares from 2,499");
  await shot(writer, "1-write-with-two-subjects");
  await form.getByRole("button", { name: "Write campaign" }).click();
  await writer.waitForURL(/\/email\/[0-9a-f-]+$/);
  await expect(writer.getByText("Rain, hills and fares from 2,499 (half the people get it)")).toBeVisible();

  // A test of subject B, to the writer only.
  const tests = writer.getByRole("region", { name: "Send yourself a test" });
  await expect(tests).toContainText(`One copy goes to ${writerEmail} only`);
  await tests.getByLabel("Subject line").selectOption("b");
  await tests.getByRole("button", { name: "Send test" }).click();
  await expect(tests.getByText("On its way to your inbox.")).toBeVisible();
  expect(Object.values(sendQueued(writer, true))).toEqual(["sent"]);
  await writer.reload();
  await expect(writer.getByTestId("test-sends")).toContainText("Sent to you");
  await expect(writer.getByTestId("test-sends")).toContainText("Subject B");
  await shot(writer, "2-test-sent");

  // Sent now: each half gets its own subject.
  await writer.getByLabel(/Yes, email/).check();
  await writer.getByRole("button", { name: "Send campaign" }).click();
  await expect(writer.getByTestId("campaign-status")).toHaveText("Queued");
  const sent = Object.values(sendQueued(writer)) as { status: string }[];
  expect(sent.map((s) => s.status)).toEqual(["sent"]);
  await writer.reload();
  await expect(writer.getByTestId("campaign-status")).toHaveText("Sent");
  const halves = writer.getByTestId("subject-halves");
  await expect(halves).toContainText("Subject A");
  await expect(halves).toContainText("Rain, hills and fares from 2,499");
  await expect(halves.getByRole("row", { name: /People/ })).toHaveText(/People\s*2\s*2/);
  await expect(writer.getByRole("region", { name: "Send yourself a test" })).toHaveCount(0);
  await shot(writer, "3-two-subjects-results");

  // A second campaign, set to go tomorrow at 10:00.
  await writer.getByRole("link", { name: "All campaigns" }).click();
  await form.getByLabel("Name", { exact: true }).fill("Festival greeting");
  await form.getByRole("button", { name: "Write campaign" }).click();
  await writer.waitForURL(/\/email\/[0-9a-f-]+$/);
  const send = writer.getByRole("region", { name: "Send" });
  await send.getByLabel(/Send at/).fill(tomorrowAtTen());
  await send.getByLabel(/Yes, email/).check();
  await send.getByRole("button", { name: "Send campaign" }).click();
  await expect(writer.getByTestId("campaign-status")).toHaveText("Scheduled");
  await expect(writer.getByText(/^Scheduled for \d+ recipients?\.$/)).toBeVisible();
  await expect(writer.getByTestId("campaign-send-at")).toContainText("10:00");
  // Its time is ahead: nothing goes yet.
  expect(sendQueued(writer)).toEqual({});
  // Cancelling asks first, and says nothing has gone.
  await writer.getByRole("button", { name: "Cancel campaign" }).click();
  await expect(
    writer.getByText("Cancel the campaign? Nothing has gone yet: it stops before its time and can no longer be sent."),
  ).toBeVisible();
  await shot(writer, "4-scheduled");
  await writer.getByRole("link", { name: "All campaigns" }).click();
  await expect(writer.getByTestId("email-campaigns")).toContainText("Scheduled");
  await shot(writer, "5-campaign-list");
});
