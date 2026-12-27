import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * Browser tests run no worker, so nothing is read from or sent to WhatsApp here: the helper
 * reads the simulated number's messages as the account's sync would (`read`), or sends the
 * queued WhatsApp replies as the reply workflow would (`send`).
 */
function whatsapp(page: Page, mode: "read" | "send"): Record<string, number | string> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_whatsapp_messages", mode, match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, number | string>;
}

test("whatsapp inbox: messages come in, STOP opts out, a reply goes inside the 24-hour window", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `wa-inbox-${stamp}@example.test`, "Chat Co", "Main");
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated WhatsApp" });
  await page.getByLabel("Display name").fill("Fares line");
  await page.getByLabel("Account ID").fill(`waba-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText(/"Fares line" connected\./)).toBeVisible();
  // Asha asks about fares; Ravi sends STOP, which needs nobody.
  expect(whatsapp(page, "read")).toEqual({ new: 1, escalated: 0 });

  await openPage(page, "Comments & messages");
  const items = page.getByTestId("comment");
  await expect(items).toHaveCount(2);
  const question = items.filter({ hasText: "Do you have fares to Shimla this weekend?" });
  await expect(question.getByText("New", { exact: true })).toBeVisible();
  await expect(question.getByText(/on Fares line/)).toBeVisible();
  await expect(question.getByTestId("reply-window")).toContainText("You can reply on WhatsApp until");
  await expect(question.getByRole("link", { name: /^Open .+'s contact$/ })).toBeVisible();

  const stop = items.filter({ hasText: "STOP" });
  await expect(stop.getByText("Handled", { exact: true })).toBeVisible();
  await expect(stop.getByText(/Asked to stop marketing messages: WhatsApp opt-out recorded/)).toBeVisible();
  // Nothing can be sent to a number that said STOP: no reply box, and the card says why.
  await expect(stop.getByTestId("reply-blocked")).toContainText(/do-not-contact list|asked to stop/);
  await expect(stop.getByLabel("Reply")).toHaveCount(0);

  // The reply goes through the gateway as this person, to the contact's number.
  // The limit counts characters as the API does (an emoji is one), and the browser never
  // cuts the text: past 4096 the form is held back with a plain message (B07).
  await question.getByLabel("Reply").fill("x".repeat(4097));
  expect(await question.getByLabel("Reply").evaluate((el) => (el as HTMLTextAreaElement).validationMessage)).toBe(
    "Keep this to 4096 characters. It has 4097 now.",
  );
  await question.getByLabel("Reply").fill("Yes: from 2,499 rupees on Saturday.");
  expect(await question.getByLabel("Reply").evaluate((el) => (el as HTMLTextAreaElement).validity.valid)).toBe(true);
  await question.getByRole("button", { name: "Send reply" }).click();
  await expect(question.getByText(/^Queued: it goes out as you once your rules allow it/)).toBeVisible();
  await expect(question.getByTestId("reply").getByText("Sending", { exact: true })).toBeVisible();
  expect(whatsapp(page, "send")).toEqual({ "Yes: from 2,499 rupees on Saturday.": "sent" });
  await page.reload();
  const answered = page.getByTestId("comment").filter({ hasText: "Do you have fares to Shimla this weekend?" });
  await expect(answered.getByTestId("reply").getByText("Sent", { exact: true })).toBeVisible();
  await expect(answered.getByText("Handled", { exact: true })).toBeVisible();

  // Writing to the brand made Ravi a contact with no opt-in; his STOP opted the number out.
  await page.getByTestId("comment").filter({ hasText: "STOP" }).getByRole("link", { name: /^Open .+'s contact$/ }).click();
  await expect(page.getByText("wrote to the brand on WhatsApp", { exact: true })).toBeVisible();
  await expect(page.getByText("WhatsApp STOP").first()).toBeVisible();
  await expect(page.getByText(/^Asked to stop/).first()).toBeVisible();
});
