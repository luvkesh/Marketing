import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("command palette: Ctrl K goes to pages and finds records by name", async ({ browser }) => {
  const page = await onboard(browser, `palette-${Date.now()}@example.test`, "Palette Co", "Main");
  await page.getByRole("link", { name: "Products" }).click();
  await page.getByLabel("SKU").fill("GOA-01");
  await page.getByLabel("Name", { exact: true }).fill("Goa beach holiday");
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText("Goa beach holiday added.")).toBeVisible();
  await page.getByRole("link", { name: "Home" }).click();

  // The keyboard shortcut opens it; pages are listed and filtered as you type.
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Search this brand" });
  const search = palette.getByRole("combobox", { name: "Search pages and records" });
  await expect(search).toBeFocused();
  await search.fill("pause");
  await expect(palette.getByRole("option")).toHaveText([/Pause switches/]);
  await search.press("Enter");
  await page.waitForURL("**/pauses");
  await expect(palette).toBeHidden();

  // Records come from the search API; arrow keys choose, Enter opens the page that lists it.
  await page.getByRole("button", { name: /^Search…/ }).click();
  await search.fill("goa");
  const product = palette.getByRole("option", { name: /Goa beach holiday/ });
  await expect(product).toContainText("SKU GOA-01");
  await expect(product).toContainText("Product");
  await expect(palette.getByText("1 record matches “goa”.")).toBeVisible();
  await search.press("ArrowDown");
  await expect(product).toHaveAttribute("aria-selected", "true");
  await search.press("Enter");
  await page.waitForURL("**/catalog");

  // Nothing found is said plainly; Escape closes.
  await page.keyboard.press("Control+k");
  await search.fill("zzzz");
  await expect(palette.getByText("No records match “zzzz”.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(palette).toBeHidden();
});
