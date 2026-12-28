import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/**
 * Spark Radar on test data: an account watched, its standout videos with their lift and what
 * was different, an opening line saved in the person's own words, and the list of accounts.
 */
test("Spark Radar: watch an account, see what is taking off and save an opening line", async ({ browser }) => {
  const page = await onboard(browser, `radar-${Date.now()}@example.test`, "Radar Works", "Main");
  await openPage(page, "Spark Radar");
  await expect(page.getByText("Nothing taking off yet")).toBeVisible();

  await page.getByLabel("Handle").fill("@goa_trips");
  await page.getByText("More options").click();
  await page.getByLabel("Use test data (simulated videos, badged Demo)").check();
  await page.getByRole("button", { name: "Watch", exact: true }).click();
  await expect(page.getByText("Watching it now. Its videos are read.")).toBeVisible();

  // Both videos taking off as tiles; the top one in the spotlight, with what was different.
  await expect(page.getByTestId("spark-tile")).toHaveCount(2);
  const top = page.getByTestId("spark");
  await expect(top).toHaveCount(1);
  await expect(top).toContainText("its usual views");
  await expect(top).toContainText("What was different");
  await expect(top.getByText("Demo data")).toBeVisible();

  const line = top.getByLabel("Your version of the line");
  await line.fill("I stopped doing this on Sundays");
  await top.getByRole("button", { name: "Save this opening line" }).click();
  // The saved video says so, and its save form makes way.
  await expect(top.getByText("Line saved")).toBeVisible();
  const hooks = page.getByTestId("radar-hooks");
  await expect(hooks).toContainText("I stopped doing this on Sundays");
  await expect(hooks).toContainText("@goa_trips on Instagram");
  await expect(page.getByRole("button", { name: "Plan my next 7 videos" })).toBeVisible();

  const accounts = page.getByTestId("radar-accounts");
  await expect(accounts).toContainText("@goa_trips");
  await accounts.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByText("Nothing taking off yet")).toBeVisible();
});
