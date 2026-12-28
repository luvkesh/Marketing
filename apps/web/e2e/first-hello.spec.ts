import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("First Hello: a person turns instant comment replies on and off", async ({ browser }) => {
  const page = await onboard(browser, `first-hello-${Date.now()}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Comments & messages");
  const card = page.getByTestId("first-hello");
  await expect(card.getByText("First Hello", { exact: true })).toBeVisible();
  await expect(card.getByText("Off", { exact: true })).toBeVisible();
  await expect(card.getByText(/^Off\. New comments wait here for you/)).toBeVisible();

  await card.getByRole("button", { name: "Turn First Hello on" }).click();
  await expect(card.getByText("First Hello is on.")).toBeVisible();
  await expect(card.getByText("On", { exact: true })).toBeVisible();
  // A new business has no account that takes comment replies yet.
  await expect(card.getByText("On, but no connected account takes comment replies yet.")).toBeVisible();
  await expect(card.getByTestId("first-hello-today")).toContainText("Last 24 hours: 0 replied");
  if (process.env.SCREENSHOT_DIR) {
    await page.screenshot({ path: `${process.env.SCREENSHOT_DIR}/first-hello-on.png`, fullPage: false });
  }

  await card.getByRole("button", { name: "Turn First Hello off" }).click();
  await expect(card.getByText("First Hello is off.")).toBeVisible();
  await expect(card.getByText("Off", { exact: true })).toBeVisible();
});
