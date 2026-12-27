import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { marketer } from "./studio-helpers";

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

async function connect(page: Page, platform: string, name: string, ref: string) {
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: platform });
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Account ID").fill(ref);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText(`${platform} account "${name}" connected.`)).toBeVisible();
}

const META = "Meet the people who plan your trips, and how we help families travel across India.";

/**
 * A day counted from today in the brand's time zone (India, the new business's country here):
 * the before window is the brand's days, so UTC dates miss its last day from 18:30 UTC.
 */
const BRAND_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" });
const day = (offset: number) => BRAND_DAY.format(new Date(Date.now() + offset * 86_400_000));

test("website: a live change's page is read by the site's accounts and shown before and after, never as a cause", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `pages-${stamp}@example.test`, "Pages Co", "Main");
  const domain = `wp-${stamp}.wordpress.simulated.invalid`;
  await connect(owner, "Simulated WordPress", "Main site", `wp-${stamp}`);
  await connect(owner, "Simulated Search Console", "Main search", domain);
  await connect(owner, "Simulated Google Analytics", "Main analytics", `prop-${stamp}`);
  await openPage(owner, "Website");
  await owner.getByLabel("Name", { exact: true }).fill("Main site");
  await owner.getByRole("button", { name: "Add site" }).click();
  await owner.waitForURL(/\/website\/[0-9a-f-]+$/);
  const siteUrl = owner.url();

  // A data manager links the accounts that read the site's pages.
  const accounts = owner.getByRole("region", { name: "Page numbers" });
  await expect(accounts.getByText("No account reads this site's pages yet.")).toBeVisible();
  await accounts.getByLabel("Main search (Simulated Search Console)").check();
  await accounts.getByLabel("Main analytics (Simulated Google Analytics)").check();
  await accounts.getByRole("button", { name: "Save accounts" }).click();
  await expect(accounts.getByText("2 accounts read this site's pages.", { exact: false })).toBeVisible();
  await expect(accounts.getByTestId("page-account")).toHaveCount(2);
  await expect(accounts.getByTestId("page-account").first()).toContainText("Reads 0 of 25 pages.");

  // A marketer changes /about; the owner approves it; it goes live.
  const writer = await marketer(browser, owner, `pages-writer-${stamp}@example.test`);
  await writer.goto(siteUrl);
  const about = writer.getByTestId("site-page").filter({ has: writer.getByText("/about", { exact: true }) });
  await about.getByRole("link", { name: "Change this page" }).click();
  await writer.getByLabel("Title", { exact: true }).fill("About our team");
  await writer.getByLabel("Meta description").fill(META);
  await writer.getByRole("button", { name: "Save draft" }).click();
  await writer.waitForURL(/\/changes\/[0-9a-f-]+$/);
  const changeUrl = writer.url();
  // Not live yet: nothing to compare.
  await expect(writer.getByRole("region", { name: "Before and after" })).toHaveCount(0);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await expect(writer.getByTestId("change-status").getByText("In review", { exact: true })).toBeVisible();
  await owner.goto(changeUrl);
  await owner.getByRole("button", { name: "Approve" }).click();
  await expect(owner.getByTestId("change-status").getByText("Approved", { exact: true })).toBeVisible();
  await writer.reload();
  await writer.getByRole("button", { name: "Publish" }).click();
  await expect(writer.getByTestId("change-status").getByText("Queued", { exact: true })).toBeVisible();
  expect(Object.values(publishQueued(writer))).toEqual(["published"]);

  // Live: both accounts read its page now; the windows are stated, never as a cause.
  await owner.goto(changeUrl);
  const compared = owner.getByRole("region", { name: "Before and after" });
  await expect(compared).toContainText("Went live ");
  await expect(compared).toContainText("A difference is not evidence that the change caused it");
  await expect(compared.getByTestId("before-after-account")).toHaveCount(2);
  const traffic = compared.getByRole("table", { name: "Main analytics before and after" });
  const sessions = traffic.getByTestId("before-after-landing_sessions");
  await expect(sessions.getByTestId("before")).toHaveText("Read for 0 of 28 days.");
  await expect(sessions.getByTestId("after")).toHaveText(/^The 28 days after it went live end on \d{1,2} [A-Z][a-z]{2} \d{4}\.$/);
  await owner.goto(siteUrl);
  await expect(accounts.getByTestId("page-account").first()).toContainText("Reads 1 of 25 pages.");

  // The days before, read by hand from Integrations (browser tests run no worker).
  await openPage(owner, "Connected accounts");
  const analytics = owner.getByRole("region", { name: "Main analytics account" });
  await analytics.getByText("Sync numbers").click();
  await analytics.getByLabel("From").fill(day(-28));
  await analytics.getByLabel("To").fill(day(-1));
  await analytics.getByRole("button", { name: "Sync now" }).click();
  await expect(analytics.getByText(/^Synced: stored 56 new or changed numbers/)).toBeVisible();
  await owner.goto(changeUrl);
  await expect(sessions.getByTestId("before")).toHaveText(/^[\d,]+( \(may still change\))?$/);
  await expect(traffic.getByTestId("before-after-landing_key_event_rate").getByTestId("before")).toContainText("%");
  // The search account has not read those days: it says so rather than showing zero.
  const search = compared.getByRole("table", { name: "Main search before and after" });
  await expect(search.getByTestId("before-after-page_clicks").getByTestId("before")).toHaveText("Read for 0 of 28 days.");
});
