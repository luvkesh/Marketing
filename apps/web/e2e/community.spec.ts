import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/** Browser tests run no worker, so nothing reaches a twin: read comments as a sync would. */
function readComments(page: Page, accountRef: string): { new: number; escalated: number } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_comments", match[1]!, match[2]!, accountRef], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as { new: number; escalated: number };
}

test("community: comments come in, a rule sends some to a person, people decide and reply", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `community-${stamp}@example.test`, "Chatter Labs", "Main");
  await page.getByRole("link", { name: "Community" }).click();
  await expect(page.getByRole("heading", { name: "Community", exact: true })).toBeVisible();
  await expect(page.getByText("No comments yet")).toBeVisible();

  await page.getByRole("link", { name: "Integrations" }).click();
  await page.getByLabel("Platform").selectOption({ label: "Simulated Instagram" });
  await page.getByLabel("Display name").fill("Hills page");
  await page.getByLabel("Account ID").fill(`ig-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated Instagram account "Hills page" connected.')).toBeVisible();
  const counts = readComments(page, `ig-${stamp}`);
  expect(counts.escalated).toBeGreaterThan(0);
  expect(counts.new).toBeGreaterThan(0);

  // Home leads to the comments a person must answer.
  await page.getByRole("link", { name: "Home", exact: true }).click();
  const attention = page.getByRole("region", { name: "Needs attention" });
  const need = counts.escalated === 1 ? "1 comment needs a person" : `${counts.escalated} comments need a person`;
  await expect(attention.getByText(`${need}: a rule found a legal, press, safety or refund topic.`)).toBeVisible();
  await attention.getByRole("link", { name: "Open" }).click();
  await expect(page).toHaveURL(/\/community\?status=escalated$/);
  const items = page.getByTestId("comment");
  await expect(items).toHaveCount(counts.escalated);
  await expect(page.getByTestId("escalated-because").first()).toContainText("Why a person: escalation_terms@1: ");
  await expect(items.first().getByText("Escalate, by a rule")).toBeVisible();
  await expect(items.first().getByText("demo", { exact: true })).toBeVisible();
  await expect(items.first().getByText("On a post not published from here")).toBeVisible();

  // A person handles one: it leaves the queue, with their category and note.
  const first = items.first();
  const text = await first.locator("p").first().innerText();
  await first.getByLabel("Category").selectOption({ label: "Complaint" });
  await first.getByLabel("Note (optional)").fill("Called them back");
  await first.getByRole("button", { name: "Mark handled" }).click();
  await expect(items).toHaveCount(counts.escalated - 1);

  // New comments wait uncategorized; one is dismissed.
  await page.getByRole("link", { name: /^New/ }).click();
  await expect(items).toHaveCount(counts.new);
  await expect(items.first().getByText("Not categorized yet")).toBeVisible();
  await items.first().getByRole("button", { name: "Dismiss" }).click();
  await expect(items).toHaveCount(counts.new - 1);

  await page.getByRole("link", { name: "All", exact: true }).click();
  await expect(items).toHaveCount(counts.new + counts.escalated);
  const handled = items.filter({ hasText: "Called them back" });
  await expect(handled).toHaveCount(1);
  await expect(handled.getByText(text, { exact: true })).toBeVisible();
  await expect(handled.getByText("Handled", { exact: true })).toBeVisible();
  await expect(handled.getByText("Complaint, by a person")).toBeVisible();
  await expect(handled.getByRole("button", { name: "Back to new" })).toBeVisible();

  // A reply is queued for the reply workflow, which sends it through the gateway as this
  // person (browser tests run no worker, so it stays queued here).
  const open = items.filter({ hasText: "New" }).first();
  await open.getByLabel("Reply").fill("Thank you, we have sent you a message.");
  await open.getByRole("button", { name: "Send reply" }).click();
  await expect(open.getByText(/^Queued: it goes out through the Action Gateway as you/)).toBeVisible();
  const reply = open.getByTestId("reply");
  await expect(reply).toHaveCount(1);
  await expect(reply.getByText("Sending", { exact: true })).toBeVisible();
  await expect(reply.getByText("Thank you, we have sent you a message.")).toBeVisible();

  // The community manager (an AI agent) is asked to sort the new comments; with no worker
  // here it stays reading, and nothing is sent.
  const triage = page.getByTestId("triage");
  await expect(triage.getByText("AI suggestions", { exact: true })).toBeVisible();
  await triage.getByRole("button", { name: "Suggest categories and replies" }).click();
  await expect(triage.getByText(/^Reading \d+ new comments?\.$/)).toBeVisible();
  await expect(triage.getByRole("button", { name: "Suggest categories and replies" })).toHaveCount(0);
});
