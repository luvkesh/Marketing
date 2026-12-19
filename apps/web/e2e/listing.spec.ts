import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** No Temporal worker runs here: send the queued changes to the twin as the workflow would. */
function sendQueued(page: Page): void {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync(
    "uv",
    ["run", "python", "-m", "tests.e2e_listing", match[1]!, match[2]!],
    {
      cwd: path.join(__dirname, "..", "..", "api"),
      encoding: "utf8",
    },
  );
}

function day(offset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

test("google listing: see what needs attention, post an offer and close for a special day", async ({
  browser,
}) => {
  const stamp = Date.now();
  const page = await onboard(
    browser,
    `listing-${stamp}@example.test`,
    "Hill Stays",
    "Main",
  );
  await openPage(page, "Google listing");
  await expect(
    page.getByRole("heading", { name: "Google listing" }),
  ).toBeVisible();
  await expect(page.getByText("No Google listing connected yet")).toBeVisible();

  await openPage(page, "Connected accounts");
  await page
    .getByLabel("Platform")
    .selectOption({ label: "Simulated Google Business reviews" });
  await page.getByLabel("Display name").fill("Main shop");
  await page.getByLabel("Account ID").fill(`loc-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('account "Main shop" connected.')).toBeVisible();

  await openPage(page, "Google listing");
  const checks = page.getByTestId("listing-checks");
  await expect(
    checks.getByRole("heading", { name: "Nothing new on your listing" }),
  ).toBeVisible();
  await expect(
    checks.getByRole("link", { name: "time for a new photo" }),
  ).toBeVisible();
  await expect(checks.getByText("Demo data")).toBeVisible();
  const now = page.getByTestId("listing-now");
  await expect(now.getByRole("link")).toHaveCount(5);
  await expect(
    page.getByTestId("listing-tile-hours").getByText("Not set from here"),
  ).toBeVisible();
  // One form at a time: nothing is open until a tile or the main button is pressed.
  await expect(page.getByTestId("listing-form")).toHaveCount(0);

  await checks.getByRole("link", { name: "Post an offer" }).click();
  const form = page.getByTestId("listing-form");
  await expect(
    form.getByRole("heading", { name: "Post an offer" }),
  ).toBeVisible();
  await page.getByLabel("Offer title").fill("Monsoon sale");
  await page
    .getByLabel("What is the offer?")
    .fill("10% off hill-station stays booked this week.");
  await page.getByLabel("First day").fill(day(1));
  await page.getByLabel("Last day").fill(day(8));
  await page.getByRole("button", { name: "Post offer" }).click();
  await expect(
    page.getByText("Queued: it goes to Google as you"),
  ).toBeVisible();
  // Not live yet, so it does not count as posted: the page says a change is on the way.
  await expect(checks.getByText("1 change is on the way")).toBeVisible();
  await page.getByText("History (1)", { exact: true }).click();
  const recent = page.getByTestId("listing-updates");
  await expect(recent.getByTestId("listing-update")).toHaveCount(1);
  await expect(recent.getByText("Monsoon sale (")).toBeVisible();
  await expect(recent.getByText("Queued", { exact: true })).toBeVisible();

  await page.getByTestId("listing-tile-special").click();
  await expect(
    form.getByRole("heading", { name: "Set a special day" }),
  ).toBeVisible();
  await page.getByLabel("Day", { exact: true }).fill(day(10));
  await page.getByLabel("What is it? (optional)").fill("Founders day");
  await page.getByLabel("Closed that day").check();
  await page.getByRole("button", { name: "Save special day" }).click();
  await expect(checks.getByText("2 changes are on the way")).toBeVisible();

  // Once Google (the practice account) confirms them, both are live and the post check is gone.
  sendQueued(page);
  await page.reload();
  await page.getByText("History (2)", { exact: true }).click();
  await expect(recent.getByText("Live on Google", { exact: true })).toHaveCount(
    2,
  );
  await expect(recent.getByText(/^Founders day, .*: closed$/)).toBeVisible();
  await expect(
    checks.getByRole("heading", { name: "Time for a new photo" }),
  ).toBeVisible();
  await expect(checks.getByText("Nothing new on your listing")).toHaveCount(0);
  await expect(
    page.getByTestId("listing-tile-offer").getByText(/^Monsoon sale until /),
  ).toBeVisible();
  await expect(
    page
      .getByTestId("listing-tile-special")
      .getByText(/^Founders day, .*: closed$/),
  ).toBeVisible();
});
