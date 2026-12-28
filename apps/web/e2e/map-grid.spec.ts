import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/**
 * Map Grid on test data: no Google key is needed, every square is made up and badged, and a
 * real check is not offered until the platform has a Places API key and the business is picked.
 */
test("Map Grid: words, a check with test data, a grid of positions and who is first", async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await onboard(browser, `mapgrid-${Date.now()}@example.test`, "Grid Works", "Main");
  await openPage(page, "Map Grid");
  await expect(page.getByText("Set up Map Grid first")).toBeVisible();
  await expect(page.getByTestId("map-grid-not-connected")).toBeVisible();

  // Pick the business from Google's matches (the test twin answers).
  const place = page.getByTestId("map-grid-place");
  await hydrated(place.getByLabel("Business name and town"));
  await place.getByLabel("Business name and town").fill("Grid Works Delhi");
  await place.getByRole("button", { name: "Search Google" }).click();
  await expect(page.getByTestId("map-grid-candidates")).toContainText("Google Maps");
  await page.getByTestId("map-grid-candidates").getByRole("button", { name: "This is us" }).first().click();
  await expect(place).toContainText("Picked.");

  const words = page.getByLabel("Words customers search");
  await hydrated(words);
  await words.fill("travel agent\nvisa help");
  await page.getByLabel("Grid size").selectOption("5");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("navigation", { name: "Search words" })).toBeVisible();

  await expect(page.getByRole("button", { name: "Check now" })).toHaveCount(0);
  await page.getByRole("button", { name: "Try with test data" }).click();
  const grid = page.getByTestId("map-grid");
  await expect(grid.getByTestId("map-grid-cell")).toHaveCount(25);
  await expect(page.getByText("Test data").first()).toBeVisible();
  await expect(page.getByTestId("map-grid-number").first()).not.toContainText("Not known");

  await grid.getByRole("listitem", { name: /^At your shop/ }).click();
  const point = page.getByTestId("map-grid-point");
  await expect(point).toContainText("At your shop: number");
  await expect(point).toContainText("(you)");

  // The other word has its own grid.
  await page.getByRole("navigation", { name: "Search words" }).getByRole("link", { name: "visa help" }).click();
  await expect(page.getByText("No check for this word yet")).toBeVisible();
});
