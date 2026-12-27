import { expect, test } from "@playwright/test";

import { PAUSED_LINE, VOICE_SAMPLES, examplePlan } from "../lib/landing-demos";
import { EXPLAIN } from "../lib/site-explainers";

test.describe("trying the examples by hand", () => {
  // Less motion: nothing plays by itself, so every example waits for the visitor's own presses.
  test.use({ reducedMotion: "reduce" });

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
});

test("landing page examples: each plays by itself once on screen, and a visitor's touch takes it over", async ({ page }) => {
  await page.goto("/");
  const control = page.locator("#step-control");
  await control.scrollIntoViewIfNeeded();
  // The first sentence lights up, then the example moves on its own to "Act alone".
  await expect(control.locator('.sgx-beat[aria-current="step"]')).toContainText(EXPLAIN.control[0]!.say);
  await expect(
    control.getByRole("group", { name: "Publish posts" }).getByRole("button", { name: "Act alone" }),
  ).toHaveAttribute("aria-pressed", "true", { timeout: 20_000 });
  await expect(control.getByText("Playing by itself.", { exact: false })).toBeVisible();
  // A press inside the example hands it over: no sentence is lit any more, and it stays put.
  await control.getByRole("group", { name: "Change ad budgets" }).getByRole("button", { name: "Suggest" }).click();
  await expect(control.getByText("It's yours to try.")).toBeVisible();
  await expect(control.locator('.sgx-beat[aria-current="step"]')).toHaveCount(0);
  await expect(control.getByRole("button", { name: "Play it again" })).toBeVisible();
});

test("landing page examples: nothing plays by itself for a visitor who asked for less motion, until they press Play", async ({
  browser,
}) => {
  const context = await browser.newContext({ reducedMotion: "reduce" });
  const page = await context.newPage();
  await page.goto("/");
  const setup = page.locator("#step-setup");
  await setup.scrollIntoViewIfNeeded();
  await page.waitForTimeout(1500);
  await expect(setup.locator('.sgx-beat[aria-current="step"]')).toHaveCount(0);
  await expect(setup.getByRole("button", { name: "Read and fill in for me" })).toBeVisible();
  // Every sentence is there to read without playing.
  for (const b of EXPLAIN.setup) await expect(setup.getByText(b.say)).toBeVisible();
  await setup.getByRole("button", { name: "Play it for me" }).click();
  await expect(setup.locator('.sgx-beat[aria-current="step"]')).toContainText(EXPLAIN.setup[0]!.say);
  await context.close();
});
