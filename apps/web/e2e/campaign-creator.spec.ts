import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

test("campaign creator: Foodie Friday on 8 Fridays, then a follow-up series the day after", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const page = await onboard(browser, `creator-${stamp}@example.test`, "Creator Works", "Main");

  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("More bookings");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "More bookings" added.')).toBeVisible();

  await openPage(page, "Campaigns");
  await page.waitForURL(/\/campaigns$/);
  await page.getByRole("link", { name: "Plan a series of posts" }).click();
  await page.waitForURL(/\/campaigns\/creator$/);
  await expect(page.getByRole("heading", { name: "Campaign creator" })).toBeVisible();

  // The weekly example is chosen: Foodie Friday, 8 posts on Fridays.
  const show = page.getByRole("button", { name: "Show the posts" });
  await hydrated(show);
  await expect(page.getByRole("button", { name: /A weekly theme/ })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Foodie Friday");
  await show.click();
  const posts = page.getByRole("list", { name: "Posts of Foodie Friday" }).getByRole("listitem");
  await expect(posts).toHaveCount(8);
  for (const text of await posts.allInnerTexts()) expect(text).toMatch(/^\d+\s*Fri, /);
  await expect(posts.first()).toContainText("Foodie Friday: 1 of 8");

  await page.getByRole("button", { name: "Plan 8 posts" }).click();
  await expect(page.getByText("“Foodie Friday” is planned.")).toBeVisible();

  // A follow-up series on the same campaign starts the day after its last Friday.
  await page.getByRole("link", { name: "Add a follow-up series" }).click();
  await expect(page.getByRole("heading", { name: "Add posts to Foodie Friday" })).toBeVisible();
  await expect(page.getByText("Already in this campaign: Foodie Friday.")).toBeVisible();
  await page.getByLabel("What it is about").fill("Our kitchen");
  const more = page.getByRole("button", { name: "Show the posts" });
  await hydrated(more);
  await more.click();
  await expect(page.getByRole("list", { name: "Posts of Follow-up" }).getByRole("listitem")).toHaveCount(7);
  await expect(page.getByText("Our kitchen: what it is", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Plan 7 posts" }).click();
  await expect(page.getByText("Added to “Foodie Friday”.")).toBeVisible();

  await page.getByRole("link", { name: "Back to Campaigns" }).last().click();
  const tile = page.getByRole("article", {
    name: "Foodie Friday",
    exact: true,
  });
  await expect(tile.getByText("Foodie Friday: one theme, fresh each time, Fridays · 8 posts")).toBeVisible();
  await expect(tile.getByText("Follow-up: explainers, Every 2 days · 7 posts")).toBeVisible();
});
