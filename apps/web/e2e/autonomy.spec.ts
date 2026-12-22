import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("autonomy: raising a level shows what it unlocks and needs a second factor", async ({ browser }) => {
  const page = await onboard(browser, `autonomy-${Date.now()}@example.test`, "Trusting Co", "Main");
  await openPage(page, "AI permissions");
  const now = page.getByRole("region", { name: "Right now" });
  await expect(now).toContainText("Right now for Main");
  await expect(now).toContainText("Suggest only");
  await expect(now.getByRole("list", { name: "Always asks you first" })).toContainText("Connect an account");
  await expect(page.getByRole("region", { name: "Current levels" })).toHaveCount(0);

  // Every level is a tile with its own picture; the finer choices wait behind one click.
  const tile = (name: string) => page.locator('[data-slot="option-tile"]', { hasText: name });
  const pill = (name: string) => page.locator('[data-slot="segmented-option"]', { hasText: name });
  await tile("Ask first").click();
  await pill("All brands").click();
  await expect(page.getByRole("radio", { name: "All brands" })).toBeChecked();
  await page.getByText("Only for some work (optional)").click();
  await page.getByLabel("Kind of work", { exact: true }).selectOption({ label: "Social posts" });
  await page.getByRole("button", { name: "See what changes" }).click();

  const preview = page.getByRole("region", { name: "Preview" });
  await expect(preview).toContainText("All brands · Social posts");
  const publish = preview.getByTestId("change-group").filter({ hasText: "Publish content" });
  await expect(publish).toContainText("Suggest only");
  await expect(publish).toContainText("Do it after approval");
  await expect(publish.getByText("More freedom")).toBeVisible();
  await expect(preview.getByText("Send a WhatsApp broadcast")).toBeVisible();

  // The box must be ticked; then MFA step-up before anything is saved.
  await preview.getByLabel("Why the change?").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Save: Ask first" }).click();
  await expect(preview.getByText("Confirm it's you with your sign-in code, then press “Save: Ask first” again. Nothing was changed.")).toBeVisible();
  await preview.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  // Back on the same preview.
  await expect(preview.getByText("Publish content")).toBeVisible();
  await preview.getByLabel("Why the change?").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Save: Ask first" }).click();
  await expect(page.getByText("Saved: Ask first.")).toBeVisible();
  const current = page.getByRole("region", { name: "Current levels" });
  await expect(current.getByRole("listitem").filter({ hasText: "All brands · Social posts" })).toContainText("Ask first");

  // Lowering one channel needs no acknowledgement.
  await tile("Prepare for you").click();
  await pill("This brand (Main)").click();
  // The finer choices stay open after saving, so they are not opened again.
  await expect(page.getByLabel("Kind of work", { exact: true })).toBeVisible();
  await page.getByLabel("Kind of work", { exact: true }).selectOption({ label: "Social posts" });
  await page.getByLabel("Channel", { exact: true }).fill("instagram");
  await page.getByRole("button", { name: "See what changes" }).click();
  await expect(preview.getByTestId("change-group").filter({ hasText: "Publish content" })).toContainText("Prepare for a person");
  await expect(preview.getByRole("checkbox")).toHaveCount(0);
  await preview.getByLabel("Why the change?").fill("Instagram needs a person");
  await preview.getByRole("button", { name: "Save: Prepare for you" }).click();
  await expect(page.getByText("Saved: Prepare for you.")).toBeVisible();
  await expect(current.getByRole("listitem").filter({ hasText: "Main · Social posts · Instagram" })).toContainText(
    "Prepare for you",
  );
});
