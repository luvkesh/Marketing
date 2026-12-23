import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { freshPage, hydrated, onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/**
 * Browser tests run no worker, so no email goes out from here: the helper sends the queued
 * campaigns on the simulated provider as the EmailCampaign workflow would, and returns
 * each one's status and the unsubscribe page of its first message.
 */
function sendQueued(page: Page): Record<string, { status: string; unsubscribe: string | null }> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_send_email", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, { status: string; unsubscribe: string | null }>;
}

async function addContact(page: Page, email: string, agreed: boolean): Promise<void> {
  await openPage(page, "Contacts");
  await page.waitForURL(/\/contacts$/);
  await hydrated(page.getByRole("button", { name: "Add a contact" }));
  await page.getByRole("button", { name: "Add a contact" }).click();
  const add = page.getByRole("dialog", { name: "Add a contact" });
  await add.getByLabel("Email", { exact: true }).fill(email);
  if (agreed) {
    await add.getByLabel("Agreed to marketing email").check();
    await add.getByRole("button", { name: "How they agreed" }).click();
    await add.getByLabel("How we know").fill("Newsletter box on the fares page");
    await add.getByLabel("Notice they saw").fill("2026-12");
  }
  await add.getByLabel("Sample contact, for trying the simulated email provider").check();
  await add.getByRole("button", { name: "Add contact" }).click();
  await page.waitForURL(/\/contacts\/[0-9a-f-]+$/);
  await expect(page.getByTestId("reach-email")).toHaveText(agreed ? "Can be reached" : "Has not agreed");
}

test("email: consented contacts get a campaign in batches, and an unsubscribe link keeps the person out", async ({
  browser,
}) => {
  // Three people, an import, a send run by a subprocess and a second campaign. On a busy CI
  // runner it ran out of 60 s twice at its very last step (PR 512), like the other long specs.
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `mail-${stamp}@example.test`, "Mail Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated email" });
  await owner.getByLabel("Display name").fill("Newsletter");
  await owner.getByLabel("Account ID").fill(`news-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Newsletter" connected\./)).toBeVisible();

  // Contacts: two agreed to email, one did not; one more comes from a file.
  await openPage(owner, "Contacts");
  await expect(owner.getByText("No contacts yet")).toBeVisible();
  await addContact(owner, "asha@example.test", true);
  await addContact(owner, "ravi@example.test", true);
  await addContact(owner, "meera@example.test", false);
  await openPage(owner, "Contacts");
  await owner.waitForURL(/\/contacts$/);
  await hydrated(owner.getByRole("button", { name: "Import a file" }));
  await owner.getByRole("button", { name: "Import a file" }).click();
  const file = owner.getByRole("dialog", { name: "Import a CSV file" });
  await file.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "contacts.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "email,email_opt_in_at,consent_evidence,notice_version\nzoya@example.test,2026-12-01,Event sign-up sheet,2026-12\n",
    ),
  });
  await file.getByLabel("Sample contacts, for trying the simulated email provider").check();
  await file.getByRole("button", { name: "Import" }).click();
  await expect(file.getByText("Imported 1 row.")).toBeVisible();
  await owner.reload();
  await expect(owner.getByTestId("contacts-summary")).toHaveText(
    "0 contacts, 0 can be emailed, 0 on WhatsApp; sample: 4 contacts, 3 can be emailed, 0 on WhatsApp",
  );

  // An approved newsletter, written by a marketer and approved by the owner.
  await planEntry(owner, "Monsoon newsletter", "Email newsletter", dayFromNow(30));
  const writer = await marketer(browser, owner, `writer-${stamp}@example.test`);
  await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city, from 2,499 rupees.");

  await openPage(writer, "Email");
  await expect(writer.getByTestId("email-senders")).toContainText("sender checks in place (SPF, DKIM and DMARC)");
  const form = writer.getByRole("region", { name: "Write a campaign" });
  await form.getByLabel("Name", { exact: true }).fill("Monsoon newsletter");
  await form.getByRole("button", { name: "Write campaign" }).click();
  await writer.waitForURL(/\/email\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("campaign-status")).toHaveText("Draft");
  await expect(writer.getByTestId("campaign-audience")).toHaveText("3 contacts agree to email now.");
  await writer.getByLabel(/Yes, email/).check();
  await writer.getByRole("button", { name: "Send campaign" }).click();
  await expect(writer.getByTestId("campaign-status")).toHaveText("Queued");
  await expect(writer.getByTestId("campaign-counts")).toHaveText("3: 3 waiting");
  // The send card is gone with the draft; the page still says what happened.
  await expect(writer.getByText("Queued for 3 recipients. It goes out in batches.")).toBeVisible();

  const sent = Object.values(sendQueued(writer));
  expect(sent).toHaveLength(1);
  expect(sent[0]!.status).toBe("sent");
  await writer.reload();
  await expect(writer.getByTestId("campaign-status")).toHaveText("Sent");
  await expect(writer.getByTestId("campaign-counts")).toHaveText("3: 3 sent");
  await writer.getByRole("button", { name: "Show each recipient" }).click();
  await expect(writer.getByTestId("recipients").getByRole("row")).toHaveCount(4);
  // The provider's events, read with the account's sync: every message delivered.
  await expect(writer.getByTestId("campaign-email_delivery_rate")).toContainText("100.00");
  await expect(writer.getByTestId("campaign-email_delivery_rate")).toContainText("calculated");
  await expect(writer.getByTestId("campaign-email_complaint_rate")).toContainText("0.000");

  // The first recipient follows the link in the email: no sign-in, and opening it changes nothing.
  const reader = await freshPage(browser);
  await reader.goto(sent[0]!.unsubscribe!);
  await expect(reader.getByRole("heading", { name: "Unsubscribe from Mail Co (Main)" })).toBeVisible();
  await expect(reader.getByText("Stop marketing email from Mail Co (Main) to a***@example.test?")).toBeVisible();
  await reader.getByRole("button", { name: "Unsubscribe" }).click();
  await expect(reader.getByRole("heading", { name: "You are unsubscribed" })).toBeVisible();

  // Their address is suppressed for the organization, and the next campaign leaves them out.
  await openPage(owner, "Contacts");
  await expect(owner.getByTestId("suppressions")).toContainText("Unsubscribed");
  await expect(owner.getByTestId("suppressions")).toContainText("asha@example.test");
  await expect(owner.getByTestId("contacts-summary")).toHaveText(
    "0 contacts, 0 can be emailed, 0 on WhatsApp; sample: 4 contacts, 2 can be emailed, 0 on WhatsApp",
  );
  await writer.getByRole("link", { name: "All campaigns" }).click();
  await form.getByLabel("Name", { exact: true }).fill("Second newsletter");
  await form.getByRole("button", { name: "Write campaign" }).click();
  await writer.waitForURL(/\/email\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("campaign-audience")).toHaveText("2 contacts agree to email now.");
});
