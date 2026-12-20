import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("sales assistant: it needs products, then a person turns it on and off", async ({ browser }) => {
  const page = await onboard(browser, `sales-assistant-${Date.now()}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Comments & messages");
  const card = page.getByTestId("sales-assistant");
  await expect(card.getByText("WhatsApp sales assistant")).toBeVisible();
  await expect(card.getByText("Off", { exact: true })).toBeVisible();
  await expect(card.getByText("Add your products first: the assistant answers from them.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Turn the assistant on" })).toHaveCount(0);

  await openPage(page, "Products");
  await page.getByLabel("SKU").fill("SHIMLA-2N");
  await page.getByLabel("Name", { exact: true }).fill("Shimla weekend, 2 nights");
  await page.getByLabel("Price").fill("8,999");
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText("Shimla weekend, 2 nights added.")).toBeVisible();

  await openPage(page, "Comments & messages");
  await expect(card.getByText("(1 now)")).toBeVisible();
  await card.getByRole("button", { name: "Turn the assistant on" }).click();
  await expect(card.getByText("The sales assistant is on.")).toBeVisible();
  await expect(card.getByText("On", { exact: true })).toBeVisible();
  // A new business starts at the lowest level, where the assistant only drafts.
  await expect(card.getByText(/^On, drafting only\./)).toBeVisible();
  if (process.env.SCREENSHOT_DIR) {
    await page.screenshot({ path: `${process.env.SCREENSHOT_DIR}/sales-assistant-on.png`, fullPage: false });
  }

  await card.getByRole("button", { name: "Turn the assistant off" }).click();
  await expect(card.getByText("The sales assistant is off.")).toBeVisible();
  await expect(card.getByText("Off", { exact: true })).toBeVisible();
});
