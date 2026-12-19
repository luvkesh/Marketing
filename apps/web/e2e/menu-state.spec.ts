import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

// The server draws the menu as the person left it. Drawn with defaults instead, a group
// opened earlier popped open when the page hydrated, and a click on it at that moment closed
// it: the page the person (or a spec) asked for never came.
test("menu: a group opened earlier is drawn open by the server, before the page hydrates", async ({ browser }) => {
  const page = await onboard(browser, `menu-${Date.now()}@example.test`, "Menu Co", "Main");
  await openPage(page, "Costs");
  await expect(page.getByRole("heading", { name: "Costs", exact: true })).toBeVisible();
  await openPage(page, "Home");
  await expect(page.getByRole("heading", { name: "Home" })).toBeVisible();

  const html = await (await page.context().request.get(page.url())).text();
  const trigger = /<button[^>]*aria-expanded="(true|false)"[^>]*>(?:(?!<\/button>).)*Results &amp; money/s.exec(html);
  expect(trigger?.[1]).toBe("true");

  await page.reload();
  await openPage(page, "Costs");
  await expect(page.getByRole("heading", { name: "Costs", exact: true })).toBeVisible();
});
