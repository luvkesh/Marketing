import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

test("best time to post: a new business gets no made-up time, only why there is none yet", async ({ browser }) => {
  const page = await onboard(browser, `best-time-${Date.now()}@example.test`, "Best Time Co", "Main");
  await openPage(page, "Calendar");
  await page.waitForURL(/\/calendar$/);

  const plan = page.getByRole("region", { name: "Plan an entry" });
  const hint = plan.getByTestId("best-time");
  // Nothing is said before a channel is chosen.
  await hydrated(plan.getByLabel("Channel and format"));
  await expect(hint).toHaveCount(0);

  await plan.getByLabel("Channel and format").selectOption({ label: "Instagram carousel" });
  await expect(hint).toHaveAttribute("data-status", "none");
  await expect(hint).toContainText("No best time for Instagram yet.");
  await expect(hint).toContainText("None of your posts here from the last 180 days have results yet. A suggestion needs 12");
  // The time stays what the person typed: nothing is filled in for them.
  await expect(plan.getByLabel("Time")).toHaveValue("10:00");
  await expect(plan.getByRole("button", { name: /^Use / })).toHaveCount(0);
  await expect(hint.getByRole("progressbar", { name: "Posts with results" })).toHaveAttribute("aria-valuenow", "0");
  await expect(hint).toContainText("0 of 12 posts with results");

  // Channels whose results are not read as posts get no hint at all.
  await plan.getByLabel("Channel and format").selectOption({ label: "Email newsletter" });
  await expect(hint).toHaveCount(0);
});
