import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { dayFromNow, marketer, planEntry, sendForChecks } from "./studio-helpers";

/**
 * P4 exit demo (backlog 4.6.1): an approved brief becomes master content and three channel
 * adaptations with a generated image; one adaptation fails QA and its revision passes;
 * the image shows its cost, model, licence and QA history, and asking for it again does
 * not make or pay for it twice.
 */

async function adaptation(writer: Page, masterUrl: string, placement: string, text: string): Promise<string> {
  await writer.goto(`${masterUrl}/adapt`);
  await writer.getByLabel("Channel and format").selectOption(placement);
  await writer.getByRole("button", { name: "Continue" }).click();
  await writer.getByLabel("Text", { exact: true }).fill(text);
  await writer.getByLabel("Use Misty hills").check();
  await expect(writer.getByTestId("count-media")).toContainText("1 chosen.");
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await sendForChecks(writer);
  await expect(writer.getByTestId("qa-check").first()).toBeVisible();
  return writer.url();
}

async function approve(owner: Page, url: string): Promise<void> {
  await owner.goto(url);
  await owner.getByRole("button", { name: "Approve channel version" }).click();
  await expect(owner.getByText("Approved for this channel.")).toBeVisible();
}

test("P4 exit: brief to master content to three adaptations with assets, through QA", async ({ browser }) => {
  test.setTimeout(180_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `p4-owner-${stamp}@example.test`, "P4 Co", "Main");
  await planEntry(owner, "Monsoon getaways", "Instagram post", dayFromNow(30));

  // A generated image: costed and licensed; the same request again is not paid twice.
  await openPage(owner, "Media library");
  await owner.getByLabel("Title", { exact: true }).nth(1).fill("Misty hills");
  await owner.getByLabel("Describe the image").fill("Misty hills at dawn, a small train");
  await owner.getByRole("button", { name: "Generate" }).click();
  await expect(owner.getByText('Made "Misty hills". It is being checked like an upload.')).toBeVisible({
    timeout: 30_000,
  });
  await owner.getByLabel("Describe the image").fill("Misty hills at dawn, a small train");
  await owner.getByRole("button", { name: "Generate" }).click();
  await expect(owner.getByText("Already made from the same request")).toBeVisible();
  const assetsUrl = owner.url();

  // The brief, written by a marketer and approved by the owner.
  const writer = await marketer(browser, owner, `p4-writer-${stamp}@example.test`);
  await openPage(writer, "Studio");
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages", { exact: true }).fill("Hill stations are a short flight away");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  // In review: the writer may take it back, but only an approver sees Approve.
  await expect(writer.getByRole("button", { name: "Back to draft" })).toBeVisible();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. The main version can be written now.")).toBeVisible();

  // Master content, through QA, approved by someone else.
  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill("Cool hill towns for the monsoon.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Main message").fill("The hills are a short flight away.");
  await writer.getByLabel("Text", { exact: true }).fill("Hill stations are a short flight away, and cool all monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  const masterUrl = writer.url();
  await sendForChecks(writer);
  await expect(writer.getByTestId("qa-check").first()).toBeVisible();
  await owner.goto(masterUrl);
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("Approved. Channel versions can be made now.")).toBeVisible();

  // Instagram: a figure no claim supports fails QA; the revision passes.
  const first = await adaptation(writer, masterUrl, "instagram/post", "Save 40% on hill flights this monsoon.");
  const qa = writer.getByTestId("qa-panel");
  await expect(qa.getByText("Figure not in the claims this content names")).toBeVisible();
  await writer.getByRole("button", { name: "Back to draft" }).click();
  await writer.getByRole("link", { name: "Edit as a new version" }).click();
  await expect(writer.getByLabel("Use Misty hills")).toBeChecked();
  await writer.getByLabel("Text", { exact: true }).fill("Cool hill stations, a short flight away. #monsoon");
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL((url) => url.pathname.includes("/studio/adaptations/") && !first.endsWith(url.pathname));
  await expect(writer.getByRole("heading", { name: "Instagram post, version 2" })).toBeVisible();
  await sendForChecks(writer);
  await expect(qa.getByTestId("qa-check").first()).toBeVisible();
  await expect(qa.getByText("failed")).toHaveCount(0);
  const instagram = writer.url();

  // LinkedIn and X.
  const linkedin = await adaptation(writer, masterUrl, "linkedin/post", "Hill stations are a short flight away this monsoon.");
  await expect(qa.getByText("failed")).toHaveCount(0);
  const x = await adaptation(writer, masterUrl, "x/post", "Hills, a short flight away. #monsoon");
  await expect(qa.getByText("failed")).toHaveCount(0);
  for (const url of [instagram, linkedin, x]) await approve(owner, url);

  await owner.goto(masterUrl);
  const made = owner.getByTestId("adaptation");
  await expect(made).toHaveCount(4);
  for (const name of ["Instagram post, version 2", "LinkedIn post, version 1", "X post, version 1"]) {
    await expect(made.filter({ hasText: name }).getByText("approved")).toBeVisible();
  }
  await expect(made.filter({ hasText: "Instagram post, version 1" }).getByText("Replaced")).toBeVisible();

  // The image: how it was made, its cost and model, its licence and its QA history.
  await owner.goto(assetsUrl);
  const hills = owner.getByTestId("asset").filter({ hasText: "Misty hills" });
  await expect(hills).toHaveCount(1);
  await hills.getByRole("link", { name: "Misty hills" }).click();
  await owner.waitForURL(/\/assets\/[0-9a-f-]{36}$/);
  await expect(owner.getByText(/Made with Practice pictures, shape 4:5, variation 0, \$0\.04/).filter({ visible: true })).toBeVisible();
  await expect(owner.getByText("Practice file: not for posting").first()).toBeVisible();
  const history = owner.getByTestId("asset-qa");
  // The rule checks of each version, then the QA team's reviews of those that passed them.
  const checks = history.getByRole("listitem").filter({ hasText: "· checks" });
  await expect(checks).toHaveCount(4);
  await expect(history.getByRole("listitem").filter({ hasText: "· AI review" })).toHaveCount(6);
  await expect(checks.filter({ hasText: "Instagram post, version 1" }).getByText("failed")).toBeVisible();
  for (const name of ["Instagram post, version 2", "LinkedIn post, version 1", "X post, version 1"]) {
    await expect(checks.filter({ hasText: name }).getByText("passed")).toBeVisible();
  }
});
