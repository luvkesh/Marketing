import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/** Browser tests run no worker: publish the brand's scheduled posts as the workflow would. */
function publishDue(page: Page): Record<string, string> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_publish", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, string>;
}

test("studio publishing: schedule to a simulated account, post one by hand, move and cancel", async ({ browser }) => {
  test.setTimeout(150_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `pub-owner-${stamp}@example.test`, "Publish Co", "Main");
  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));

  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated LinkedIn" });
  await owner.getByLabel("Display name").fill("Company page");
  await owner.getByLabel("Account ID").fill(`li-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated LinkedIn account "Company page" connected.')).toBeVisible();

  const writer = await marketer(browser, owner, `pub-writer-${stamp}@example.test`);
  const adaptationUrl = await approvedAdaptation(owner, writer, "Escape to the hills this monsoon. #monsoon");

  // The writer (a marketer) schedules it at the calendar's time on the simulated page.
  await writer.goto(adaptationUrl);
  const panel = writer.getByTestId("publishing");
  await expect(panel.getByText("Not scheduled anywhere yet.")).toBeVisible();
  await expect(panel.getByLabel("Where").locator("option")).toHaveText([
    "Company page (demo): publish automatically",
    "No account: a person posts it",
  ]);
  await panel.getByRole("button", { name: "Schedule" }).click();
  await expect(panel.getByText("Scheduled.", { exact: true })).toBeVisible();
  const auto = panel.getByTestId("publication").filter({ hasText: "Company page" });
  await expect(auto.getByText("scheduled", { exact: true })).toBeVisible();
  await expect(auto.getByText("Demo data", { exact: true })).toBeVisible();

  // A second one there is not offered (r2 N10); one by hand is fine.
  await expect(panel.getByLabel("Where").locator("option")).toHaveText(["No account: a person posts it"]);
  await panel.getByLabel("Where").selectOption({ label: "No account: a person posts it" });
  await panel.getByRole("button", { name: "Schedule" }).click();
  const byHand = panel.getByTestId("publication").filter({ hasText: "By hand" });
  // With every place taken, the form gives way to a line saying so.
  await expect(panel.getByTestId("schedule-taken")).toHaveText(
    "Already scheduled everywhere it can go. Cancel one above to schedule it again.",
  );
  await expect(byHand.getByText("to post by hand")).toBeVisible();
  // The person sees what to post, exactly as approved: the copy to paste and the media.
  const task = byHand.getByTestId("post-by-hand");
  await expect(task.getByLabel("Text")).toHaveValue("Escape to the hills this monsoon. #monsoon");
  await expect(task.getByText("No pictures: text only.")).toBeVisible();

  // Marking it posted needs a link to a LinkedIn post.
  await byHand.getByLabel("Link to the post").fill("https://example.com/post/1");
  await byHand.getByRole("button", { name: "Mark as posted" }).click();
  await expect(byHand.getByText("That is not a link to a post on this channel.")).toBeVisible();
  await byHand.getByLabel("Link to the post").fill(`https://www.linkedin.com/posts/publish-co-${stamp}`);
  await byHand.getByRole("button", { name: "Mark as posted" }).click();
  await expect(byHand.getByText("posted by hand")).toBeVisible();
  await expect(byHand.getByRole("link", { name: "Open the post (not verified)" })).toBeVisible();

  // Move the automatic one a day later, then cancel it.
  const later = `${dayFromNow(31)}T11:30`;
  await auto.getByLabel(/^New time/).fill(later);
  await auto.getByRole("button", { name: "Move" }).click();
  await expect(auto.getByText("New time saved.")).toBeVisible();
  await expect(auto.getByLabel(/^New time/)).toHaveValue(later);
  await auto.getByRole("button", { name: "Cancel" }).click();
  await expect(auto.getByText("cancelled", { exact: true })).toBeVisible();

  // The Studio's publishing list shows both.
  await openPage(writer, "Studio");
  await writer.getByRole("link", { name: "Publishing" }).click();
  await writer.waitForURL(/\/studio\/publishing$/);
  const rows = writer.getByTestId("publication-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: "By hand" }).getByText("posted by hand")).toBeVisible();
  await expect(rows.filter({ hasText: "Company page" }).getByText("cancelled")).toBeVisible();

  // The calendar marks the entry with its post (the cancelled one does not count).
  const brandBase = /^\/o\/[^/]+\/b\/[^/]+/.exec(new URL(writer.url()).pathname)![0];
  await writer.goto(`${brandBase}/calendar?view=list&date=${dayFromNow(30)}`);
  const entryRow = writer.getByRole("row").filter({ hasText: "Monsoon getaways" });
  await expect(entryRow.getByTestId("post-mark")).toHaveText("Posted");

  // Scheduled again and published (as the workflow would), the post can be taken down. An
  // edit needs a newer approved version first.
  await writer.goto(adaptationUrl);
  await panel.getByLabel("Where").selectOption({ label: "Company page (demo): publish automatically" });
  await panel.getByRole("button", { name: "Schedule" }).click();
  // Its only place is now taken, so the form gives way to the line that says so.
  await expect(panel.getByText("Already scheduled everywhere it can go. Cancel one above to schedule it again.")).toBeVisible();
  expect(Object.values(publishDue(writer))).toEqual(["published"]);
  await writer.reload();
  const live = panel.getByTestId("publication").filter({ hasText: "published" });
  await expect(live.getByTestId("edit-reason")).toHaveText(
    "Approve a new version of the adaptation first; an edit sends its text.",
  );
  await live.getByRole("button", { name: "Delete the post" }).click();
  await expect(live.getByTestId("post-change")).toHaveCount(0);
  await live.getByLabel(/Take this post down from the platform/).check();
  await live.getByRole("button", { name: "Delete the post" }).click();
  await expect(live.getByTestId("post-change")).toHaveText(/Delete the post: on its way, through your controls\./);
  await expect(live.getByRole("button", { name: "Delete the post" })).toHaveCount(0);
});
