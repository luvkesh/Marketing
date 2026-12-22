import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/**
 * Browser tests run no worker, so nothing reaches WhatsApp from here: the helper submits the
 * queued templates on the simulated account as the WhatsAppTemplate workflow would, then
 * reads the account's templates as its hourly sync would, and returns each one's status.
 */
function submitQueued(page: Page): Record<string, string> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_whatsapp", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, string>;
}

test("whatsapp: an approved broadcast becomes a template, submitted once and approved by Meta", async ({ browser }) => {
  // A long story (two people sign up, an account is connected, a brief is started, approved and
  // adapted, then a Python helper runs): about 25 s alone. On a busy CI runner it ran out of the
  // default 60 s while waiting for the new brief to open (two branches, 2026-12-22).
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `wa-${stamp}@example.test`, "Chat Co", "Main");
  await openPage(owner, "WhatsApp");
  await expect(owner.getByText("No WhatsApp account connected").first()).toBeVisible();
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WhatsApp" });
  await owner.getByLabel("Display name").fill("Fares line");
  await owner.getByLabel("Account ID").fill(`waba-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Fares line" connected\./)).toBeVisible();

  // An approved broadcast, written by a marketer and approved by the owner.
  await planEntry(owner, "Monsoon fares", "WhatsApp broadcast", dayFromNow(30));
  const writer = await marketer(browser, owner, `writer-${stamp}@example.test`);
  const adaptation = await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city, from 2,499 rupees.");

  await writer.goto(adaptation);
  const panel = writer.getByRole("region", { name: "WhatsApp templates" });
  await expect(panel.getByText("None has been made from this content yet.")).toBeVisible();
  await panel.getByRole("link", { name: "Submit as a template" }).click();
  await writer.waitForURL(/\/whatsapp\?adaptation=/);
  const form = writer.getByRole("region", { name: "Submit a template" });
  await form.getByLabel("Template name").fill("monsoon_fares");
  await form.getByLabel("Language").selectOption("en");
  await form.getByRole("button", { name: "Submit for Meta's review" }).click();
  await writer.waitForURL(/\/whatsapp\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("template-status")).toHaveText("Queued");
  await expect(writer.getByTestId("template-sendable")).toHaveText(
    "Cannot be sent: only a template Meta approved is sent.",
  );
  await expect(writer.getByTestId("template-preview")).toContainText("Five hill stations within two hours");

  // The same name again in the same language is refused before anything is sent.
  await writer.getByRole("link", { name: "All templates" }).click();
  await form.getByLabel("Template name").fill("monsoon_fares");
  await form.getByRole("button", { name: "Submit for Meta's review" }).click();
  await expect(form.getByText("The account has a template with this name in this language. Choose another name.")).toBeVisible();

  const statuses = submitQueued(writer);
  expect(statuses).toEqual({ monsoon_fares: "approved", hello_world: "approved" });

  // Meta's review and the sample made in WhatsApp Manager, as the account's read brought them.
  await openPage(owner, "WhatsApp");
  const account = owner.getByRole("region", { name: "Simulated WhatsApp: Fares line" });
  const ours = account.getByRole("listitem").filter({ hasText: "monsoon_fares" });
  await expect(ours).toContainText("Approved by Meta");
  await expect(ours).toContainText("Made from approved content");
  const sample = account.getByRole("listitem").filter({ hasText: "hello_world" });
  await expect(sample).toContainText("Made in WhatsApp Manager");
  await expect(account.getByText(/Last read from WhatsApp/)).toBeVisible();
  await ours.getByRole("link", { name: "monsoon_fares" }).click();
  await expect(owner.getByTestId("template-status")).toHaveText("Approved by Meta");
  await expect(owner.getByTestId("template-sendable")).toHaveText("Can be sent in broadcasts.");

  // The content's page lists it with Meta's answer.
  await writer.goto(adaptation);
  await expect(panel.getByRole("listitem").filter({ hasText: "monsoon_fares" })).toContainText("Approved by Meta");
});
