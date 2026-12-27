import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("objectives: weights from the reference mock save as 1.8/1.8/35.7/35.7/25.0", async ({ browser }) => {
  const page = await onboard(browser, `obj-${Date.now()}@example.test`, "Weights Co", "Main");
  await openPage(page, "Goals");
  const names = ["Brand awareness", "Engagement", "Revenue growth", "Profitability", "Retention"];
  for (const name of names) {
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByRole("button", { name: "Add goal" }).click();
    await expect(page.getByText(`Goal "${name}" added.`)).toBeVisible();
  }
  const raw = [5, 5, 100, 100, 70];
  for (const [i, name] of names.entries()) {
    await page.getByLabel(`${name} importance`).fill(String(raw[i]));
  }
  await expect(page.getByText("Your numbers add up to 280; they are scaled to make 100%.")).toBeVisible();
  await page.getByRole("button", { name: "Save weights" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  await page.reload();
  const expected = ["1.8%", "1.8%", "35.7%", "35.7%", "25.0%"];
  for (const [i, name] of names.entries()) {
    const row = page.locator("li").filter({ has: page.getByLabel(`${name} importance`) });
    await expect(row.locator("span.tabular-nums")).toHaveText(expected[i]!);
  }
  await expect(page.getByText("Current: version 1")).toBeVisible();

  // A target with no starting point needs a reason; missing is never zero.
  await page.getByRole("link", { name: "Revenue growth" }).click();
  await page.getByLabel("Number to track", { exact: true }).selectOption({ value: "cac" });
  await page.getByLabel("Target", { exact: true }).fill("900");
  await page.getByRole("button", { name: "Save target" }).click();
  await expect(page.getByText("Enter a starting point, or say why it is not known.")).toBeVisible();
  await page.getByLabel("Starting point", { exact: true }).fill("1000");
  await page.getByLabel("Currency", { exact: true }).click();
  await page.getByRole("combobox", { name: "Search currencies" }).fill("₹");
  await page.keyboard.press("Enter");
  await expect(page.getByLabel("Currency", { exact: true })).toContainText("INR");
  await page.getByLabel("The main number for this goal").check();
  await page.getByRole("button", { name: "Save target" }).click();
  await expect(page.getByText("Target saved.")).toBeVisible();
  // Numbers read as money, not as stored decimals; the tab names the goal, then the page.
  const target = page.getByRole("row").filter({ hasText: "Main number" });
  await expect(target.getByText("₹1,000", { exact: true })).toBeVisible();
  await expect(target.getByText("₹900", { exact: true })).toBeVisible();
  await expect(page).toHaveTitle(/ · Goals · AutoGrow X$/);
  // Where it stands: nothing is measured yet, so no number and no bar, never a zero.
  const stands = page.getByTestId("goal-progress");
  await expect(stands).toContainText("Cost to win a customer");
  await expect(stands.getByRole("progressbar")).toHaveCount(0);
  await expect(stands.getByText("Unavailable", { exact: false })).toBeAttached();

  // A goal can be changed after it is added: here it gets the limit it was missing.
  const change = page.getByRole("region", { name: "Change this goal" });
  await change.getByRole("button", { name: "Change the goal" }).click();
  await change.getByLabel("Limit 1", { exact: true }).fill("Spend at most INR 5 lakh a month");
  await change.getByLabel("Name", { exact: true }).fill("Revenue growth 2027");
  await change.getByRole("button", { name: "Save goal" }).click();
  await expect(change.getByText("Goal saved.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Revenue growth 2027" })).toBeVisible();
  await expect(page.getByText("Budget: Spend at most INR 5 lakh a month")).toBeVisible();
  await page.getByRole("main").getByRole("link", { name: "Goals", exact: true }).click();
  const goal = page.locator("li").filter({ has: page.getByRole("link", { name: "Revenue growth 2027" }) });
  await expect(goal.getByText("Ready")).toBeVisible();
});

test("company profile versions and guideline confirmation", async ({ browser }) => {
  const page = await onboard(browser, `prof-${Date.now()}@example.test`, "Profile Co", "Main");
  await openPage(page, "Company profile");
  await page.getByLabel("Industry").fill("Travel");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  await page.getByLabel("Industry").fill("Online travel");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved as version 2.")).toBeVisible();
  await page.reload();
  await page.getByRole("link", { name: "Compare with current" }).click();
  await expect(page.getByText("Version 1 → 2")).toBeVisible();
  await expect(page.locator("dd").filter({ hasText: "Online travel" })).toBeVisible();
  await page.getByRole("button", { name: "Restore" }).click();
  await expect(page.getByText("Version 1 restored as version 3.")).toBeVisible();

  await openPage(page, "Brand guidelines");
  await page.getByText("Tone of voice").click();
  await page.getByLabel("Tone of voice guideline").fill("Warm, clear, never pushy.");
  await page.getByRole("button", { name: "Confirm section" }).first().click();
  await expect(page.getByText("Confirmed as version 1.")).toBeVisible();
  await page.reload();
  await expect(page.getByText("1 of 17 sections confirmed.", { exact: false })).toBeVisible();
});
