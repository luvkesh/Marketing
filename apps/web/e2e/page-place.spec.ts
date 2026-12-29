import { expect, test } from "@playwright/test";

import { freshPage } from "./helpers";

/**
 * A Refresh keeps the person's place (owner, 2026-12-29): the chosen tab, an open panel and a
 * picked option go in the address after `#` (packages/ui place.ts, components/page-place.tsx)
 * and come back after a reload. Typed words never go in the address.
 */
test("page place: tab, panel and choice stay after a refresh", async ({ browser }) => {
  const page = await freshPage(browser);
  await page.goto("/css-lib");
  const tab = page.getByRole("tab", { name: "On a mos-track" });
  await expect(tab).toBeVisible();
  // Until the page is interactive a click does nothing; the tab turns active once it is.
  await expect(async () => {
    await tab.click();
    await expect(tab).toHaveAttribute("data-state", "active", { timeout: 1000 });
  }).toPass();
  await page.getByRole("button", { name: "Disclosure: more options" }).click();
  await page.getByRole("radiogroup", { name: "Segmented", exact: true }).getByText("Dark", { exact: true }).click();
  await expect(page).toHaveURL(/#.*tab=two/);
  await expect(page).toHaveURL(/open=disclosure-more-options/);
  await expect(page).toHaveURL(/lib-theme=dark/);

  await page.reload();
  await expect(page.getByRole("tab", { name: "On a mos-track" })).toHaveAttribute("data-state", "active");
  await expect(page.getByRole("button", { name: "Fewer options" })).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator('input[name="lib-theme"][value="dark"]')).toBeChecked();

  // Back to the first tab: the address forgets it (the page's own start needs no #).
  await page.getByRole("tab", { name: "Tabs", exact: true }).click();
  await expect(page).not.toHaveURL(/tab=/);
  await page.close();
});
