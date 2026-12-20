import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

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

function day(offset: number): string {
  return new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
}

test("inbox: comments and reviews wait in one queue, most urgent first", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `inbox-${stamp}@example.test`, "Queue Labs", "Main");
  await openPage(page, "Inbox");
  await expect(page.getByRole("heading", { name: "Inbox", exact: true })).toBeVisible();
  await expect(page.getByText("All caught up")).toBeVisible();
  await expect(page.getByTestId("inbox-summary")).toHaveText("Nothing is waiting.");

  // Comments on an Instagram account, and Google Play reviews read by a sync.
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Instagram" });
  await page.getByLabel("Display name").fill("Hills page");
  await page.getByLabel("Account ID").fill(`ig-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated Instagram account "Hills page" connected.')).toBeVisible();
  const counts = readComments(page, `ig-${stamp}`);
  expect(counts.escalated).toBeGreaterThan(0);

  await page.getByLabel("Platform").selectOption({ label: "Simulated Google Play reviews" });
  await page.getByLabel("Display name").fill("Hills app");
  await page.getByLabel("Account ID").fill(`com.hills.${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('"Hills app" connected.')).toBeVisible();
  const app = page.getByRole("region", { name: "Hills app account" });
  await app.getByText("Sync numbers").click();
  await app.getByLabel("Data").selectOption("reviews");
  await app.getByLabel("From").fill(day(-7));
  await app.getByLabel("To").fill(day(0));
  await app.getByRole("button", { name: "Sync now" }).click();
  await expect(app.getByText(/^Synced/)).toBeVisible();

  await openPage(page, "Inbox");
  const items = page.getByTestId("inbox-item");
  await expect(items.first()).toBeVisible();
  await expect(page.getByTestId("inbox-summary")).toContainText(/\d+ waiting, \d+ needs? a person\./);
  // A comment a rule sent to a person comes first.
  await expect(items.first().getByText("Needs a person", { exact: true })).toBeVisible();
  await expect(items.first().getByText(/^Why a person: [a-z]/)).toBeVisible();
  await expect(items.first().getByText(/@1/)).toHaveCount(0);
  await expect(page.locator('[data-kind="comment"]').first()).toBeVisible();
  await expect(page.locator('[data-kind="review"]').first()).toBeVisible();

  // Only reviews.
  await page.getByRole("link", { name: /^Reviews \(\d+\)$/ }).click();
  await expect(page).toHaveURL(/\/inbox\?kind=review$/);
  const reviews = await items.count();
  expect(reviews).toBeGreaterThan(0);
  await expect(page.locator('[data-kind="comment"]')).toHaveCount(0);
  await expect(items.first().getByLabel(/of 5 stars$/)).toBeVisible();

  // Setting one aside takes it out of the queue.
  await items.first().getByRole("button", { name: "Set aside" }).click();
  await expect(items).toHaveCount(reviews - 1);

  // Only what needs a person, of every kind.
  await page.getByRole("link", { name: /^Everything/ }).click();
  await expect(page).toHaveURL(/\/inbox$/);
  await page.getByRole("link", { name: /^Only what needs a person/ }).click();
  await expect(page).toHaveURL(/\/inbox\?urgency=needs_person$/);
  // The comments a rule sent to a person, and any review that names such a topic.
  await expect(page.locator('[data-kind="comment"]')).toHaveCount(counts.escalated);
  const shown = await items.count();
  await expect(items.filter({ hasText: "Needs a person" })).toHaveCount(shown);

  // A reply goes the same way as from Comments & messages: queued, then sent as this person.
  const first = items.first();
  await hydrated(first.getByRole("button", { name: "Write a reply" }));
  await first.getByRole("button", { name: "Write a reply" }).click();
  await first.getByLabel("Reply").fill("Sorry to hear that. We have written to you.");
  await first.getByRole("button", { name: "Send reply" }).click();
  // The item stays (it is answered once the platform confirms the reply) and says so.
  await expect(items.first().getByText("Reply on its way")).toBeVisible();
  await expect(items.first().getByRole("button", { name: "Write a reply" })).toHaveCount(0);
});
