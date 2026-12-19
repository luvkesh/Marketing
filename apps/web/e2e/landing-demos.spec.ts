import { expect, test } from "@playwright/test";

import { PAUSED_LINE, VOICE_SAMPLES, examplePlan } from "../lib/landing-demos";

test("landing page examples: a visitor can try the plan, voice, publishing, budget, numbers and controls", async ({
  page,
}) => {
  await page.goto("/");

  // Plan: choosing a business and a goal redraws the month; a day shows why it is there.
  const plan = page.locator("article:has(#feature-plan)");
  await plan.getByRole("button", { name: "Hotel" }).click();
  await plan.getByRole("button", { name: "More enquiries" }).click();
  const item = examplePlan("hotel", "enquiries")[2];
  await plan.getByRole("button", { name: new RegExp(`^Day ${item?.day}:`) }).click();
  await expect(plan).toContainText(item?.title ?? "");
  await expect(plan).toContainText(item?.why ?? "");

  // Create: the same brief in another voice, for another channel, with its checks.
  const create = page.locator("article:has(#feature-create)");
  await create.getByRole("button", { name: "Premium" }).click();
  await create.getByRole("button", { name: "Email" }).click();
  await expect(create.locator(".sgd-draft")).toHaveText(VOICE_SAMPLES.premium.email);
  await expect(create.getByText("Only approved statements")).toBeVisible();

  // Publish: every channel ends confirmed live.
  const publish = page.locator("article:has(#feature-publish)");
  await publish.getByRole("button", { name: "Send it out" }).click();
  await expect(publish.getByRole("button", { name: "Run it again" })).toBeVisible();
  await expect(publish.locator(".sgd-publish-state", { hasText: "Confirmed live" })).toHaveCount(5);

  // Advertise: the month stops at the limit, and asking for more is refused.
  const ads = page.locator("article:has(#feature-ads)");
  await ads.getByRole("button", { name: "Run the month" }).click();
  await expect(ads.getByText("Not one rupee over.")).toBeVisible();
  await expect(ads).toContainText("₹50,000 of ₹50,000");
  await ads.getByRole("button", { name: /Try to spend/ }).click();
  await expect(ads.getByText(/^Refused:/)).toBeVisible();

  // Measure: a missing number says so, with the reason.
  const results = page.locator("article:has(#feature-results)");
  await results.getByRole("button", { name: /Sales from email/ }).click();
  await expect(results).toContainText("A missing number is never shown as zero.");

  // Control: each action has its own setting, replies stay with a person, pause stops all.
  const control = page.locator("#control");
  await control.getByRole("group", { name: "Change ad budgets" }).getByRole("button", { name: "Act alone" }).click();
  await expect(control).toContainText("It moves money inside your limit");
  await expect(control.getByText("Always a person")).toBeVisible();
  await control.getByRole("button", { name: "Pause everything" }).click();
  await expect(control.getByText(PAUSED_LINE)).toHaveCount(3);
  await expect(control.getByRole("button", { name: "Act alone" }).first()).toBeDisabled();
});
