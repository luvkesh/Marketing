import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("campaigns: repeat a campaign on the same dates in a later year", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `repeat-${stamp}@example.test`, "Repeat Works", "Main");

  await openPage(page, "Campaigns");
  await page.waitForURL(/\/campaigns$/);
  const form = page.getByRole("region", { name: "New campaign" });
  await form.getByLabel("Name", { exact: true }).fill("Monsoon");
  await form.getByLabel("Starts").fill("2027-01-01");
  await form.getByLabel("Ends (included)").fill("2027-01-31");
  await form.getByRole("button", { name: "Add campaign" }).click();
  await expect(form.getByText('Campaign "Monsoon" added.')).toBeVisible();

  const old = page.getByRole("article", { name: "Monsoon", exact: true });
  await old.getByRole("button", { name: "Repeat", exact: true }).click();
  await expect(old.getByText("Nothing is published", { exact: false })).toBeVisible();
  await old.getByRole("button", { name: "Repeat it" }).click();
  // The same dates in a later year, named by its year, and it says where it came from.
  await expect(old.getByText(/"Monsoon \(\d{4}\)" added, starting 1 Jan \d{4}\./)).toBeVisible();
  const again = page.getByRole("article", { name: /^Monsoon \(\d{4}\)$/ });
  await expect(again).toContainText("a repeat of Monsoon");
  await expect(again.getByText("Planned", { exact: true })).toBeVisible();

  // The same day twice is refused in plain words.
  await old.getByRole("button", { name: "Repeat it" }).click();
  await expect(old.getByText("This campaign is already repeated from that day. Choose another start day.")).toBeVisible();
});
