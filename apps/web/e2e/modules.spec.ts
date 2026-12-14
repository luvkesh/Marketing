import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("objectives: weights from the reference mock save as 1.8/1.8/35.7/35.7/25.0", async ({ browser }) => {
  const page = await onboard(browser, `obj-${Date.now()}@example.test`, "Weights Co", "Main");
  await page.getByRole("link", { name: "Objectives" }).click();
  const names = ["Brand awareness", "Engagement", "Revenue growth", "Profitability", "Retention"];
  for (const name of names) {
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByRole("button", { name: "Create objective" }).click();
    await expect(page.getByText(`Objective "${name}" created.`)).toBeVisible();
  }
  const raw = [5, 5, 100, 100, 70];
  for (const [i, name] of names.entries()) {
    await page.getByLabel(`${name} raw importance`).fill(String(raw[i]));
  }
  await expect(page.getByText("Raw total 280% → normalized to 100%.")).toBeVisible();
  await page.getByRole("button", { name: "Save weights" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();
  await page.reload();
  const expected = ["1.8%", "1.8%", "35.7%", "35.7%", "25.0%"];
  for (const [i, name] of names.entries()) {
    const row = page.locator("li").filter({ has: page.getByLabel(`${name} raw importance`) });
    await expect(row.locator("span.tabular-nums")).toHaveText(expected[i]!);
  }
  await expect(page.getByText("Current: version 1")).toBeVisible();

  // A target with no baseline needs a reason; missing is never zero.
  await page.getByRole("link", { name: "Revenue growth" }).click();
  await page.getByLabel("KPI", { exact: true }).selectOption({ value: "cac" });
  await page.getByLabel("Target", { exact: true }).fill("900");
  await page.getByRole("button", { name: "Save target" }).click();
  await expect(page.getByText("Enter a baseline, or say why it is unavailable.")).toBeVisible();
  await page.getByLabel("Baseline", { exact: true }).fill("1000");
  await page.getByLabel("Currency", { exact: true }).fill("INR");
  await page.getByLabel("Primary KPI for this objective").check();
  await page.getByRole("button", { name: "Save target" }).click();
  await expect(page.getByText("Target for cac saved.")).toBeVisible();
});

test("company profile versions and guideline confirmation", async ({ browser }) => {
  const page = await onboard(browser, `prof-${Date.now()}@example.test`, "Profile Co", "Main");
  await page.getByRole("link", { name: "Company profile" }).click();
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

  await page.getByRole("link", { name: "Brand guidelines" }).click();
  await page.getByText("Tone of voice").click();
  await page.getByLabel("Tone of voice guideline").fill("Warm, clear, never pushy.");
  await page.getByRole("button", { name: "Confirm section" }).first().click();
  await expect(page.getByText("Confirmed as version 1.")).toBeVisible();
  await page.reload();
  await expect(page.getByText("1 of 17 sections confirmed.", { exact: false })).toBeVisible();
});
