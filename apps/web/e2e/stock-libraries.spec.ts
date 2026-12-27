import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

test("free libraries: search photos and sounds, save them with their licence and credit", async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await onboard(browser, `stock-${Date.now()}@example.test`, "Chai Co", "Main");
  await openPage(page, "Media library");
  await page.getByRole("link", { name: "Search free libraries" }).click();
  await expect(page.getByRole("heading", { name: "Free photos, videos and sounds" })).toBeVisible();

  // Ideas to start from; a search lists each library's results.
  await page.getByRole("link", { name: "coffee" }).click();
  const results = page.getByTestId("stock-item");
  await expect(results.first()).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Libraries" }).getByRole("link", { name: "Pexels" })).toBeVisible();
  const pexels = results.filter({ hasText: "Brown Rocks During Golden Hour" }).first();
  await expect(pexels.getByText("No credit needed")).toBeVisible();
  const save = pexels.getByRole("button", { name: "Save to my files" });
  await hydrated(save);
  await save.click();
  await expect(pexels.getByText("Saved to your Media library.")).toBeVisible();
  await save.click();
  await expect(pexels.getByText("Already in your Media library.")).toBeVisible();

  // Sounds: a credit is needed for CC BY, and the message says what to write.
  await page.getByRole("radiogroup", { name: "What are you looking for?" }).getByText("Sounds").click();
  const form = page.getByRole("search", { name: "Search free libraries" });
  await form.getByRole("textbox", { name: "Search" }).fill("door");
  await form.getByRole("button", { name: "Search", exact: true }).click();
  const door = page.getByTestId("stock-item").filter({ hasText: "Door creak" });
  await expect(door.getByText("Credit needed", { exact: true })).toBeVisible();
  const keep = door.getByRole("button", { name: "Save to my files" });
  await hydrated(keep);
  await keep.click();
  await expect(door.getByText('Put this credit with the post: "Door creak" by foley_guy, CC BY (Freesound)')).toBeVisible();

  // Both are in the library with a recorded right to use.
  await page.getByRole("main").getByRole("link", { name: "Media library", exact: true }).click();
  const files = page.getByTestId("asset");
  await expect(files.filter({ hasText: "Brown Rocks During Golden Hour" })).toBeVisible();
  await expect(files.filter({ hasText: "Door creak" }).getByText("Sound", { exact: true })).toBeVisible();
  await expect(files.filter({ hasText: "Door creak" }).getByText("OK to use")).toBeVisible();
});
