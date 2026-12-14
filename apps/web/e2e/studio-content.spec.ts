import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";
import { dayFromNow, marketer, planEntry } from "./studio-helpers";

test("studio: master content fails QA, is revised and approved, then adapted for LinkedIn", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `content-owner-${stamp}@example.test`, "Content Co", "Main");
  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `content-writer-${stamp}@example.test`);

  // The brief: the writer starts it, the owner approves it.
  await writer.getByRole("link", { name: "Studio", exact: true }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Hill stations are a short flight away");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  const briefUrl = writer.url();
  await writer.getByRole("button", { name: "Send for review" }).click();
  await expect(writer.getByRole("button", { name: "Approve brief" })).toBeVisible();
  await owner.goto(briefUrl);
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. Master content can be written for it.")).toBeVisible();

  // Version 1 states a figure that no claim supports, so QA stops it.
  await writer.reload();
  await writer.getByRole("link", { name: "Write master content" }).click();
  await writer.getByLabel("Concept").fill("Cool hill towns for the monsoon.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Core message").fill("The hills are a short flight away.");
  await writer.getByLabel("Body").fill("Save 40% on hill station flights this monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await expect(writer.getByRole("heading", { name: "Escape to the hills" })).toBeVisible();
  await writer.getByRole("button", { name: "Send to QA" }).click();
  const qa = writer.getByTestId("qa-panel");
  await expect(qa.getByText("Figure not in the claims this content names")).toBeVisible();
  await expect(qa.getByText("Figures come from approved claims")).toBeVisible();

  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("This version has not passed QA, so it cannot be approved.")).toBeVisible();

  // The writer takes it back and writes version 2 from it.
  await writer.getByRole("button", { name: "Back to draft" }).click();
  await writer.getByRole("link", { name: "Edit as a new version" }).click();
  await expect(writer.getByLabel("Headline")).toHaveValue("Escape to the hills");
  await writer.getByLabel("Body").fill("Hill stations are a short flight away, and cool all monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await expect(writer.getByText("Master content v2")).toBeVisible();
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(qa.getByTestId("qa-check").first()).toBeVisible();
  await expect(qa.getByText("failed")).toHaveCount(0);

  await owner.goto(writer.url());
  await owner.getByLabel("Note (optional)").fill("Good.");
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("Approved. It can now be adapted for channels.")).toBeVisible();

  // The LinkedIn adaptation: counted as typed, refused over the limit, then approved.
  await writer.reload();
  await writer.getByRole("link", { name: "Adapt for a channel" }).click();
  await expect(writer.getByLabel("Channel and format")).toHaveValue("linkedin/post");
  await writer.getByRole("button", { name: "Continue" }).click();
  const text = writer.getByLabel("Text", { exact: true });
  await expect(text).toHaveValue(/Escape to the hills/);
  await text.fill("x".repeat(3001));
  await expect(writer.getByTestId("count-text")).toHaveText("3001 / 3000 characters (over the limit)");
  await writer.getByRole("button", { name: "Save adaptation" }).click();
  await expect(writer.getByText("This breaks the format's limits.", { exact: false })).toBeVisible();
  await expect(writer.getByText("text: Over 3,000 characters (3,001)")).toBeVisible();
  await text.fill("Escape to the hills: hill stations are a short flight away, and cool all monsoon. #monsoon");
  await expect(writer.getByTestId("count-text")).toHaveText("90 / 3000 characters");
  await writer.getByRole("button", { name: "Save adaptation" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await expect(writer.getByRole("heading", { name: "LinkedIn post v1" })).toBeVisible();
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(writer.getByTestId("qa-panel").getByText("Within the format's limits")).toBeVisible();

  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve adaptation" }).click();
  await expect(owner.getByText("Approved for this channel.")).toBeVisible();
  await owner.getByRole("link", { name: "← Master content" }).click();
  const row = owner.getByTestId("adaptation").filter({ hasText: "LinkedIn post v1" });
  await expect(row.getByText("approved")).toBeVisible();
});
