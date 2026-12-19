import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** No Temporal worker runs here: send the queued changes to the twin as the workflow would. */
function sendQueued(page: Page): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_listing", match[1]!, match[2]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
}

function day(offset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

test("google listing: see what needs attention, post an offer and close for a special day", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `listing-${stamp}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Google listing");
  await expect(page.getByRole("heading", { name: "Google listing" })).toBeVisible();
  await expect(page.getByText("No Google listing connected yet")).toBeVisible();

  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Google Business reviews" });
  await page.getByLabel("Display name").fill("Main shop");
  await page.getByLabel("Account ID").fill(`loc-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('account "Main shop" connected.')).toBeVisible();

  await openPage(page, "Google listing");
  const checks = page.getByTestId("listing-checks");
  await expect(checks.getByText("Nothing new on your listing.")).toBeVisible();
  await expect(checks.getByText("Time for a new photo.")).toBeVisible();
  await expect(checks.getByText("Demo data")).toBeVisible();
  await expect(page.getByTestId("listing-now").getByText("Not set from here yet")).toBeVisible();

  await page.getByText("Post an offer", { exact: true }).click();
  await page.getByLabel("Offer title").fill("Monsoon sale");
  await page.getByLabel("What is the offer?").fill("10% off hill-station stays booked this week.");
  await page.getByLabel("First day").fill(day(1));
  await page.getByLabel("Last day").fill(day(8));
  await page.getByRole("button", { name: "Post offer" }).click();
  await expect(page.getByText("Queued: it goes to Google as you")).toBeVisible();
  const recent = page.getByTestId("listing-updates");
  await expect(recent.getByTestId("listing-update")).toHaveCount(1);
  await expect(recent.getByText("Monsoon sale (")).toBeVisible();
  await expect(recent.getByText("Queued", { exact: true })).toBeVisible();
  // Not live yet, so it does not count as posted: the page says a change is on the way.
  await expect(checks.getByText("1 change is on the way")).toBeVisible();

  await page.getByText("Set hours for a special day", { exact: true }).click();
  await page.getByLabel("Day", { exact: true }).fill(day(10));
  await page.getByLabel("What is it? (optional)").fill("Founders day");
  await page.getByLabel("Closed that day").check();
  await page.getByRole("button", { name: "Save special day" }).click();
  await expect(recent.getByTestId("listing-update")).toHaveCount(2);
  await expect(recent.getByText(/^Founders day, .*: closed$/)).toBeVisible();

  // Once Google (the practice account) confirms them, both are live and the post check is gone.
  sendQueued(page);
  await page.reload();
  await expect(recent.getByText("Live on Google", { exact: true })).toHaveCount(2);
  await expect(checks.getByText("Nothing new on your listing.")).toHaveCount(0);
  await expect(checks.getByText("Time for a new photo.")).toBeVisible();
  const now = page.getByTestId("listing-now");
  await expect(now.getByText("Monsoon sale (")).toBeVisible();
  await expect(now.getByText(/^Founders day, .*: closed$/)).toBeVisible();
});
