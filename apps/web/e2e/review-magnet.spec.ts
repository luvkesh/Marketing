import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("review magnet: the page says how it asks fairly and what it needs first", async ({ browser }) => {
  const page = await onboard(browser, `magnet-${Date.now()}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Review Magnet");
  await expect(page.getByRole("heading", { name: "Review Magnet" })).toBeVisible();
  const numbers = page.getByTestId("review-magnet-numbers");
  await expect(numbers.getByText("Customers asked, last 30 days")).toBeVisible();
  await expect(page.getByText("Not set up yet")).toBeVisible();
  await expect(page.getByText("Every customer is asked, happy or not.")).toBeVisible();
  // No approved message yet: the page says what to make first, and offers no form.
  await expect(page.getByText("First, an approved message")).toBeVisible();
  await expect(page.getByLabel("Your Google review link")).toHaveCount(0);
  await expect(page.getByText("No asks yet")).toBeVisible();
});
