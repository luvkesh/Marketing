import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("First Hello: a person turns instant comment replies on and off", async ({ browser }) => {
  const page = await onboard(browser, `first-hello-${Date.now()}@example.test`, "Hill Stays", "Main");
  await openPage(page, "Comments & messages");
  const card = page.getByTestId("first-hello");
  await expect(card.getByText("First Hello", { exact: true })).toBeVisible();
  const status = card.locator(".mos-live");
  await expect(status).toHaveText("Off");
  await expect(card.getByTestId("first-hello-switch")).toHaveCount(4);
  await expect(card.getByText(/^Off\. New comments wait here for you/)).toBeVisible();

  await card.getByRole("button", { name: "Turn First Hello on" }).click();
  await expect(card.getByText("First Hello is on.")).toBeVisible();
  await expect(status).toHaveText("On");
  // Both platforms' comments follow First Hello; private messages keep their own switch.
  const igComments = card.getByTestId("first-hello-switch").filter({ hasText: "Instagram · Comments" });
  await expect(igComments).toContainText("On, with First Hello");
  await igComments.getByRole("button", { name: "Turn off Instagram comments" }).click();
  await expect(igComments).toContainText("Off");
  await card.getByLabel("Your assistant's name").fill("Tara");
  await card.getByRole("button", { name: "Save the name" }).click();
  await expect(card.getByText("Your assistant is Tara.")).toBeVisible();
  // A new business has no account that takes comment replies yet.
  await expect(card.getByText("On, but no connected account takes comment replies yet.")).toBeVisible();
  await expect(card.getByTestId("first-hello-today")).toContainText("Replied on its own0");
  if (process.env.SCREENSHOT_DIR) {
    await page.screenshot({ path: `${process.env.SCREENSHOT_DIR}/first-hello-on.png`, fullPage: false });
  }

  await card.getByRole("button", { name: "Turn First Hello off" }).click();
  await expect(card.getByText("First Hello is off.")).toBeVisible();
  await expect(status).toHaveText("Off");
});
