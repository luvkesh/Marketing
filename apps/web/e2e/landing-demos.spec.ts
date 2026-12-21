import { expect, test } from "@playwright/test";

import { PAUSED_LINE, VOICE_SAMPLES, examplePlan } from "../lib/landing-demos";

test("landing page examples: a visitor can try setup, the plan, voice, the daily check-in, publishing, budget, numbers and controls", async ({
  page,
}) => {
  await page.goto("/");

  // Set it up once: the site is read, the answers checked, goals picked, accounts connected.
  const setup = page.locator("#step-setup");
  await setup.getByRole("button", { name: "Read and fill in for me" }).click();
  await setup.getByRole("button", { name: "Looks right" }).click();
  await setup.getByRole("checkbox", { name: "More website visitors" }).check();
  await expect(setup.getByRole("checkbox", { name: "More website visitors" })).toBeChecked();
  await setup.getByRole("button", { name: "Save and continue" }).click();
  for (const a of ["Instagram", "Facebook", "Google", "WhatsApp"]) await setup.getByRole("button", { name: `Connect ${a}` }).click();
  await expect(setup.getByText("All set. Your AI team gets to work.")).toBeVisible();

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

  // Markets: a version per place and language; a rupee price in the dirham market blocks approval.
  const markets = page.locator("article:has(#feature-markets)");
  await markets.getByRole("button", { name: "Chennai" }).click();
  await expect(markets.locator(".sgd-mk-text")).toHaveAttribute("lang", "ta");
  await markets.getByRole("button", { name: "Dubai" }).click();
  await markets.getByRole("button", { name: /Try a mistake/ }).click();
  await expect(markets.getByText(/is not in AED/)).toBeVisible();
  await expect(markets.getByRole("button", { name: "Approve" })).toBeDisabled();
  await markets.getByRole("button", { name: "Put the AED price back" }).click();
  await markets.getByRole("button", { name: "Approve" }).click();
  await expect(markets.getByText(/Approved by you/)).toBeVisible();

  // Measure: a missing number says so, with the reason.
  const results = page.locator("article:has(#feature-results)");
  await results.getByRole("button", { name: /Sales from email/ }).click();
  await expect(results).toContainText("A missing number is never shown as zero.");

  // Control: each action has its own setting, replies stay with a person, pause stops all.
  const control = page.locator("#step-control");
  await control.getByRole("group", { name: "Change ad budgets" }).getByRole("button", { name: "Act alone" }).click();
  await expect(control).toContainText("It moves money inside your limit");
  await expect(control.getByText("Always a person")).toBeVisible();
  await control.getByRole("button", { name: "Pause everything" }).click();
  await expect(control.getByText(PAUSED_LINE)).toHaveCount(3);
  await expect(control.getByRole("button", { name: "Act alone" }).first()).toBeDisabled();
});
