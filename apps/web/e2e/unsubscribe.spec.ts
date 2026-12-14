import { expect, test } from "@playwright/test";

// Campaign email links here; the people who follow them have no account, so nothing asks
// them to sign in. The whole flow (a real message's link, the button, the one-click POST)
// is in the API tests (tests/test_email_events.py), since browser tests send no email.
test("an unsubscribe link that is not ours says so, without a sign-in", async ({ page }) => {
  const token = "A".repeat(43);
  await page.goto(`/unsubscribe/${token}`);
  await expect(page.getByRole("heading", { name: "Unsubscribe" })).toBeVisible();
  await expect(page.getByText("This unsubscribe link is not valid.")).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/unsubscribe/${token}$`));

  const oneClick = await page.request.post(`/unsubscribe/${token}/one-click`, {
    form: { "List-Unsubscribe": "One-Click" },
  });
  expect(oneClick.status()).toBe(404);
  // Opening the one-click address goes to the page, which asks first.
  await page.goto(`/unsubscribe/${token}/one-click`);
  await expect(page).toHaveURL(new RegExp(`/unsubscribe/${token}$`));
});
