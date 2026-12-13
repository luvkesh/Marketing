import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("spend limits: raising one needs a second factor, lowering does not", async ({ browser }) => {
  const email = `stepup-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Careful Co", "Main");
  await page.getByRole("link", { name: "Costs" }).click();
  const limits = page.getByRole("region", { name: "Spend limits" });
  const daily = page.getByRole("region", { name: "Change the daily limit" });
  await expect(daily.getByLabel("Limit (USD)")).toHaveValue("25.00");

  // Raising: the API asks for a recent sign-in with a second factor, and nothing changes.
  await daily.getByLabel("Limit (USD)").fill("30.00");
  await daily.getByLabel("Reason").fill("Launch week");
  await daily.getByRole("button", { name: "Save limit" }).click();
  await expect(daily.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await expect(limits.getByText("$0.00 of $25.00 (platform default)")).toBeVisible();

  await daily.getByRole("link", { name: "Confirm it's you" }).click();
  await expect(page.getByRole("heading", { name: "Confirm it's you" })).toBeVisible();
  await expect(page.getByLabel("Email")).toHaveValue(email);
  await page.getByLabel("Authentication code").fill("12345");
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText("Enter six digits")).toBeVisible();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL("**/costs");

  await daily.getByLabel("Limit (USD)").fill("30.00");
  await daily.getByLabel("Reason").fill("Launch week");
  await daily.getByRole("button", { name: "Save limit" }).click();
  await expect(daily.getByText("Daily limit set to $30.00.")).toBeVisible();
  await expect(limits.getByText("$0.00 of $30.00", { exact: true })).toBeVisible();

  // Lowering applies at once.
  const monthly = page.getByRole("region", { name: "Change the monthly limit" });
  await monthly.getByLabel("Limit (USD)").fill("100");
  await monthly.getByLabel("Reason").fill("Pilot budget");
  await monthly.getByRole("button", { name: "Save limit" }).click();
  await expect(monthly.getByText("Monthly limit set to $100.00.")).toBeVisible();
});
