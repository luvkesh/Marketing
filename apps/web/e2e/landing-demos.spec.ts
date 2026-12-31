import { expect, test } from "@playwright/test";

import { examplePlan } from "../lib/landing-demos";
import { EXPLAIN } from "../lib/site-explainers";

test.describe("trying the examples by hand", () => {
  // Less motion: nothing plays by itself, so every example waits for the visitor's own presses.
  test.use({ reducedMotion: "reduce" });

  test("landing page examples: a visitor can try the daily check-in, the plan and the numbers", async ({
    page,
  }) => {
    await page.goto("/");

    // The daily check-in: approve the post, then move it to another day; it keeps its time.
    const daily = page.locator("#step-daily");
    await daily.getByRole("button", { name: "Approve" }).click();
    await expect(daily.getByText("All clear. Nothing is waiting for you.")).toBeVisible();
    await daily.getByRole("button", { name: "Move the post to Thursday" }).click();
    await expect(daily.getByText("Moved to Thursday. It keeps its time: 10:00.")).toBeVisible();

    // Plan: choosing a business and a goal redraws the month; a day shows why it is there.
    const plan = page.locator("article:has(#feature-plan)");
    await plan.getByRole("button", { name: "Hotel" }).click();
    await plan.getByRole("button", { name: "More enquiries" }).click();
    const item = examplePlan("hotel", "enquiries")[2];
    await plan.getByRole("button", { name: new RegExp(`^Day ${item?.day}:`) }).click();
    await expect(plan).toContainText(item?.title ?? "");
    await expect(plan).toContainText(item?.why ?? "");

    // Measure: a missing number says so, with the reason.
    const results = page.locator("article:has(#feature-results)");
    await results.getByRole("button", { name: /Sales from email/ }).click();
    await expect(results).toContainText("A missing number is never shown as zero.");

  });
});

test("landing page examples: each plays by itself once on screen, and a visitor's touch takes it over", async ({ page }) => {
  await page.goto("/");
  const daily = page.locator("#step-daily");
  await daily.scrollIntoViewIfNeeded();
  // The first sentence lights up, then the example approves the post on its own.
  await expect(daily.locator('.sgx-beat[aria-current="step"]')).toContainText(EXPLAIN.daily[0]!.say);
  await expect(daily.getByText("All clear. Nothing is waiting for you.")).toBeVisible({ timeout: 20_000 });
  await expect(daily.getByText("Playing by itself.", { exact: false })).toBeVisible();
  // A press inside the example hands it over: no sentence is lit any more, and it stays put.
  await daily.getByRole("button", { name: "Move the post to Thursday" }).click();
  await expect(daily.getByText("It's yours to try.")).toBeVisible();
  await expect(daily.locator('.sgx-beat[aria-current="step"]')).toHaveCount(0);
  await expect(daily.getByRole("button", { name: "Play it again" })).toBeVisible();
});

test("landing page examples: nothing plays by itself for a visitor who asked for less motion, until they press Play", async ({
  browser,
}) => {
  const context = await browser.newContext({ reducedMotion: "reduce" });
  const page = await context.newPage();
  await page.goto("/");
  const daily = page.locator("#step-daily");
  await daily.scrollIntoViewIfNeeded();
  await page.waitForTimeout(1500);
  await expect(daily.locator('.sgx-beat[aria-current="step"]')).toHaveCount(0);
  await expect(daily.getByRole("button", { name: "Approve" })).toBeVisible();
  // Every sentence is there to read without playing.
  for (const b of EXPLAIN.daily) await expect(daily.getByText(b.say)).toBeVisible();
  await daily.getByRole("button", { name: "Play it for me" }).click();
  await expect(daily.locator('.sgx-beat[aria-current="step"]')).toContainText(EXPLAIN.daily[0]!.say);
  await context.close();
});
