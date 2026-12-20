import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

// An address that was mistyped or cut short (an id that is not an id) is a page that does
// not exist. The API answers 422 for it, which used to show "Something went wrong".
test("a mistyped address says the page was not found, not that something went wrong", async ({ browser }) => {
  const page = await onboard(browser, `lost-${Date.now()}@example.test`, "Lost Co", "Main");
  const base = page.url().replace(/\/home$/, "");
  for (const path of ["ads/abc", "contacts/abc", "budgets/not-an-id", "email/abc", "whatsapp/broadcasts/abc", "website/abc/seo"]) {
    const response = await page.goto(`${base}/${path}`);
    expect(response?.status(), path).toBe(404);
    await expect(page.getByText("Not found"), path).toBeVisible();
    await expect(page.getByText("Something went wrong")).toHaveCount(0);
  }
  // The same holds for a brand or an organization that is not an id.
  const org = base.replace(/\/b\/.*$/, "");
  expect((await page.goto(`${org}/b/abc/home`))?.status()).toBe(404);
  await expect(page.getByText("Not found")).toBeVisible();
});
