import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("phone: the top bar fits the screen, so pages do not scroll sideways", async ({ browser }) => {
  const page = await onboard(browser, `owner-phone-${Date.now()}@example.test`, "Phone Co", "Phone Co");
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 800 });
    await page.reload();
    await expect(page.getByRole("heading", { name: "Home" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Your account" })).toBeInViewport();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  }
});

test("a visitor who is not signed in is sent back to the home page from a missing page", async ({ page }) => {
  const response = await page.goto("/no-such-page");
  expect(response?.status()).toBe(404);
  await expect(page).toHaveTitle(/Page not found/);
  await page.getByRole("link", { name: "Back to the home page" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Your entire marketing department/ })).toBeVisible();
});
