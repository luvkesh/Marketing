import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/** Sends the brand's queued site changes as the SiteChange workflow would (no worker here). */
function publishQueued(page: Page): Record<string, string> {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_site_changes", "publish", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!) as Record<string, string>;
}

test("website content: an approved blog post is drafted as a new page, goes live verified, and the calendar shows it", async ({
  browser,
}) => {
  // A long story (brief, approval, page, publish, calendar): on a busy CI runner it has run
  // out of the default 60 s near its end, like other long specs.
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `pages-${stamp}@example.test`, "Pages Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await owner.getByLabel("Display name").fill("Main site");
  await owner.getByLabel("Account ID").fill(`wp-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText('Simulated WordPress account "Main site" connected.')).toBeVisible();
  await openPage(owner, "Website");
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);

  const day = dayFromNow(30);
  await planEntry(owner, "Monsoon hill guide", "Website blog post", day);
  const writer = await marketer(browser, owner, `pages-writer-${stamp}@example.test`);
  const adaptationUrl = await approvedAdaptation(
    owner,
    writer,
    "Hill stations are a short flight away.\n\n## Getting there\n\n- Fly to Chandigarh\n- Drive up to Kasauli",
  );

  // Approved website content is drafted as a new page, not scheduled as a post.
  await writer.goto(adaptationUrl);
  const onSite = writer.getByRole("region", { name: "On the website" });
  await expect(onSite.getByText("Not drafted as a page yet.")).toBeVisible();
  await expect(onSite.getByText("Made from the title: escape-to-the-hills")).toBeVisible();
  await onSite.getByRole("button", { name: "Draft as a new page" }).click();
  await writer.waitForURL(/\/website\/[0-9a-f-]+\/changes\/[0-9a-f-]+$/);
  const changeUrl = writer.url();
  const changeId = changeUrl.split("/").at(-1)!;
  const status = writer.getByTestId("change-status");
  await expect(status.getByText("Draft", { exact: true })).toBeVisible();
  await expect(writer.getByText("/blog/escape-to-the-hills").first()).toBeVisible();
  const preview = writer.frameLocator('iframe[title="Preview of the page"]');
  await expect(preview.getByRole("heading", { name: "Getting there" })).toBeVisible();
  await expect(preview.getByText("Drive up to Kasauli")).toBeVisible();

  // Then it is any change: its checks, another person's approval, the gateway, verification.
  await writer.getByRole("button", { name: "Send for review" }).click();
  await expect(status.getByText("In review", { exact: true })).toBeVisible();
  await owner.goto(changeUrl);
  await owner.getByRole("button", { name: "Approve" }).click();
  await expect(owner.getByTestId("change-status").getByText("Approved", { exact: true })).toBeVisible();

  // Approved but not live yet: the calendar says so.
  const brandBase = /^\/o\/[^/]+\/b\/[^/]+/.exec(new URL(writer.url()).pathname)![0];
  await writer.goto(`${brandBase}/calendar?view=list&date=${day}`);
  const entryRow = writer.getByRole("row").filter({ hasText: "Monsoon hill guide" });
  await expect(entryRow.getByTestId("post-mark")).toHaveText("Page approved");

  await writer.goto(changeUrl);
  await writer.getByRole("button", { name: "Publish" }).click();
  await expect(status.getByText("Queued", { exact: true })).toBeVisible();
  expect(publishQueued(writer)).toEqual({ [changeId]: "published" });
  const live = `https://wp-${stamp}.wordpress.simulated.invalid/blog/escape-to-the-hills`;

  // The calendar marks the verified page, and the entry links to its change.
  await writer.goto(`${brandBase}/calendar?view=list&date=${day}`);
  await expect(entryRow.getByTestId("post-mark")).toHaveText("Page live, verified");
  await writer.getByRole("link", { name: /Monsoon hill guide/ }).first().click();
  const pages = writer.getByRole("region", { name: "On the website" });
  await expect(pages.getByText("Page live, verified")).toBeVisible();
  await expect(pages.getByRole("link", { name: "Open the page" })).toHaveAttribute("href", live);
  await expect(pages.getByRole("link", { name: "/blog/escape-to-the-hills" })).toHaveAttribute(
    "href",
    new URL(changeUrl).pathname,
  );

  // The content shows its live page and offers no second one.
  await writer.goto(adaptationUrl);
  await expect(onSite.getByTestId("content-pages")).toContainText("Published");
  await expect(onSite.getByRole("link", { name: live })).toBeVisible();
  await expect(onSite.getByRole("button", { name: "Draft as a new page" })).toHaveCount(0);
  await expect(onSite.getByText(/It has its page/)).toBeVisible();
});
