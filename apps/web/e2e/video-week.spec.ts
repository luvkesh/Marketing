import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

test("a week of videos: scripts become talking videos, one a day, made in one press", async ({ browser }) => {
  test.setTimeout(150_000);
  const page = await onboard(browser, `week-${Date.now()}@example.test`, "Pickle Co", "Main");
  await openPage(page, "Video maker");
  await page.getByRole("link", { name: "People in your videos" }).click();
  await page.getByLabel("Name", { exact: true }).last().fill("Ravi");
  await page.getByLabel("Describe them").fill("a calm man in his forties, grey beard, linen shirt");
  await page.getByRole("button", { name: "Make this person" }).click();
  await expect(page.getByText("Ravi", { exact: true })).toBeVisible({ timeout: 30_000 });

  await openPage(page, "Video maker");
  await page.getByRole("link", { name: "A week of videos" }).click();
  await expect(page.getByRole("heading", { name: "A week of videos" })).toBeVisible();
  const plan = page.getByRole("button", { name: "Plan the week" });
  await hydrated(plan);
  await page
    .getByLabel("Day 1")
    .fill("Most people buy pickle that sat on a shelf for a year. Ours is made every Monday. Order before Friday.");
  await page.getByLabel("Day 3").fill("Do you know what makes a good chai? Water first, then tea, then milk. We never skip the second boil.");
  await plan.click();
  await expect(page.getByText("2 videos are planned.")).toBeVisible({ timeout: 30_000 });
  const week = page.getByTestId("planned-week").getByRole("listitem");
  await expect(week).toHaveCount(2);
  await expect(week.first()).toContainText("Most people buy pickle");
  await expect(week.first()).toContainText("TikTok");

  await page.getByRole("button", { name: "Make all 2" }).click();
  await expect(week.getByText("Being made")).toHaveCount(2, { timeout: 30_000 });
  await expect(page.getByRole("button", { name: /^Make/ })).toHaveCount(0);
});
