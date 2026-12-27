import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** A teammate writes the draft: the person who approves a reply may not be its writer. */
function teammateDrafts(page: Page): { thread: string; draft: string; qa_passed: boolean } {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_seed_community_draft", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as { thread: string; draft: string; qa_passed: boolean };
}

test("conversations: watch a community, find threads, a draft is checked, approved and posted on a twin", async ({
  browser,
}) => {
  const stamp = Date.now();
  const page = await onboard(browser, `conversations-${stamp}@example.test`, "Thread Works", "Main");

  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Reddit" });
  await page.getByLabel("Display name").fill("Brand account");
  await page.getByLabel("Account ID").fill(`rd-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('Simulated Reddit account "Brand account" connected.')).toBeVisible();

  await openPage(page, "Community threads");
  await expect(page.getByRole("heading", { name: "Community threads", exact: true })).toBeVisible();
  await expect(page.getByText("No communities yet")).toBeVisible();

  await page.getByLabel("Name", { exact: true }).fill("Travel subreddit");
  await page.getByLabel("Where").selectOption({ label: "Reddit (simulated)" });
  await page.getByLabel("Place").fill("travel");
  await page.getByLabel("Search terms").fill("visa");
  await page.getByLabel("Brand replies welcome").check();
  await page.getByRole("button", { name: "Watch this community" }).click();
  await expect(page.getByText("Added. Read it now to find threads.")).toBeVisible();
  const source = page.getByTestId("source");
  await expect(source.getByText("Travel subreddit")).toBeVisible();
  await expect(source.getByText("No links", { exact: true })).toBeVisible();
  await expect(source.getByText("Demo data", { exact: true })).toBeVisible();

  await source.getByRole("button", { name: "Read now" }).click();
  await expect(page.getByText(/^Read: \d+ new threads?, 0 seen before\./)).toBeVisible();
  const threads = page.getByTestId("thread");
  await expect(threads.first()).toBeVisible();
  await expect(threads.first().getByText("Demo data", { exact: true })).toBeVisible();
  await expect(threads.first().getByText(/^Score \d+ of 100$/)).toBeVisible();

  // A draft that does not say it comes from the brand fails the checks and cannot be approved.
  const first = threads.first();
  await first.getByLabel("Draft a reply").fill("Ask at the counter, it is quicker.");
  await first.getByRole("button", { name: "Save draft" }).click();
  await expect(first.getByText("Saved, but it did not pass the checks: see what to fix below.")).toBeVisible();
  await expect(first.getByText(/^Say you are with the brand: /)).toBeVisible();

  // A teammate's draft passes; the signed-in owner approves and posts it on the twin.
  const seeded = teammateDrafts(page);
  expect(seeded.qa_passed).toBe(true);
  await page.reload();
  const draft = page.getByTestId("draft").filter({ hasText: "Checks passed" });
  await expect(draft).toHaveCount(1);
  await draft.getByRole("button", { name: "Approve" }).click();
  // The approve form goes once the thread has a reply, so the page's state is what shows.
  const reply = page.getByTestId("external-reply");
  await expect(reply.getByText("Approved, not posted yet")).toBeVisible();
  await reply.getByRole("button", { name: "Post now" }).click();
  // The answered thread leaves New: the page shows it under Answered, posted.
  await page.waitForURL(/threads=answered/);
  await expect(reply.getByText("Posted", { exact: true })).toBeVisible();
  await expect(reply.getByRole("link", { name: "Open the reply" })).toBeVisible();
  await expect(reply.getByRole("button", { name: "Post now" })).toHaveCount(0);
  // Its numbers come from measurement: none read yet, so unavailable with a reason, never 0.
  await expect(reply.getByText(/^No numbers for this reply: /)).toBeVisible();
});
