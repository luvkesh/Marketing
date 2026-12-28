import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

function day(offset: number): string {
  return new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
}

test("praise posts: a good review becomes a picture only after its writer's yes", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `praise-${stamp}@example.test`, "Glad Stays", "Main");
  await openPage(page, "Praise Posts");
  await expect(page.getByRole("heading", { name: "Praise Posts" })).toBeVisible();
  await expect(page.getByTestId("praise-numbers").getByText("On your wall of love")).toBeVisible();
  await expect(page.getByText("No praise yet")).toBeVisible();
  await expect(page.getByText("No good reviews waiting")).toBeVisible();

  // Google reviews read by a sync.
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Google Business reviews" });
  await page.getByLabel("Display name").fill("Glad listing");
  await page.getByLabel("Account ID").fill(`loc-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText('"Glad listing" connected.')).toBeVisible();
  const listing = page.getByRole("region", { name: "Glad listing account" });
  await listing.getByText("Sync numbers").click();
  await listing.getByLabel("Data").selectOption("reviews");
  await listing.getByLabel("From").fill(day(-30));
  await listing.getByLabel("To").fill(day(0));
  await listing.getByRole("button", { name: "Sync now" }).click();
  await expect(listing.getByText(/^Synced/)).toBeVisible();

  await openPage(page, "Praise Posts");
  const candidate = page.getByTestId("praise-candidate").first();
  await expect(candidate).toBeVisible();
  // Every candidate is a sample review here, so one label on the panel says so.
  await expect(page.getByTestId("praise-to-ask").getByText("Sample reviews")).toBeVisible();
  // First the ask, then their yes.
  await candidate.getByText("Ask for their yes", { exact: true }).click();
  await expect(candidate.getByLabel("Reply with this under the review")).toHaveValue(/^Thank you so much/);
  await candidate.getByText("They said yes", { exact: true }).click();
  await candidate.getByLabel("What they said, and when").fill("Replied yes under the review today");
  const save = candidate.getByRole("button", { name: "Save with their yes" });
  await hydrated(save);
  await save.click();

  const quote = page.getByTestId("praise-quote").first();
  await expect(quote).toBeVisible();
  await expect(quote.getByText("On the wall")).toBeVisible();
  const make = quote.getByRole("button", { name: "Make the picture" });
  await hydrated(make);
  await make.click();
  await expect(page.getByText("Picture made.")).toBeVisible();

  // Practice reviews never reach the public wall.
  const wallLink = await page.getByLabel("Link to the wall").inputValue();
  const wall = await browser.newPage();
  await wall.goto(new URL(wallLink).pathname);
  await expect(wall.getByRole("heading", { name: "What customers say about Main" })).toBeVisible();
  await expect(wall.getByText("Nothing here yet")).toBeVisible();
  await wall.close();
});
