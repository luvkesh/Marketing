import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("autonomy: raising a level shows what it unlocks and needs a second factor", async ({ browser }) => {
  const page = await onboard(browser, `autonomy-${Date.now()}@example.test`, "Trusting Co", "Main");
  await openPage(page, "AI permissions");
  await expect(page.getByText("Nothing set yet: the AI is at Suggest only (L1) everywhere")).toBeVisible();

  await page.getByLabel("Applies to").selectOption({ label: "All brands" });
  await page.getByLabel("Department", { exact: true }).selectOption({ label: "Social posts" });
  await page.getByLabel("Level", { exact: true }).selectOption({ label: "Ask first (L3)" });
  await page.getByRole("button", { name: "Preview" }).click();

  const preview = page.getByRole("region", { name: "Preview" });
  const publish = preview.getByRole("row", { name: /Publish content/ });
  await expect(publish).toContainText("All brands · Social posts · every channel");
  await expect(publish).toContainText("Suggest only (L1)");
  await expect(publish).toContainText("Do it after approval (L3)");
  await expect(publish.getByText("Unlocks")).toBeVisible();
  await expect(preview.getByRole("row", { name: /Send a WhatsApp broadcast/ })).toBeVisible();

  // The box must be ticked; then MFA step-up before anything is saved.
  await preview.getByLabel("Reason").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Raise to Ask first (L3)" }).click();
  await expect(preview.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await preview.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  // Back on the same preview.
  await expect(preview.getByRole("row", { name: /Publish content/ })).toBeVisible();
  await preview.getByLabel("Reason").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Raise to Ask first (L3)" }).click();
  await expect(page.getByText("Saved: Ask first (L3).")).toBeVisible();
  const current = page.getByRole("region", { name: "Current levels" });
  await expect(current.getByRole("row", { name: /All brands · Social posts · every channel · every action/ })).toContainText(
    "Ask first (L3)",
  );

  // Lowering one channel needs no acknowledgement.
  await page.getByLabel("Applies to").selectOption({ label: "This brand (Main)" });
  await page.getByLabel("Department", { exact: true }).selectOption({ label: "Social posts" });
  // A channel or one kind of action is the finer choice, folded away until wanted.
  await page.getByText("Only one channel or kind of action (optional)").click();
  await page.getByLabel("Channel", { exact: true }).fill("instagram");
  await page.getByLabel("Level", { exact: true }).selectOption({ label: "Prepare for you (L2)" });
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(preview.getByRole("row", { name: /Publish content/ })).toContainText("Prepare for a person (L2)");
  await expect(preview.getByRole("checkbox")).toHaveCount(0);
  await preview.getByLabel("Reason").fill("Instagram needs a person");
  await preview.getByRole("button", { name: "Change to Prepare for you (L2)" }).click();
  await expect(page.getByText("Saved: Prepare for you (L2).")).toBeVisible();
  await expect(current.getByRole("row", { name: /Main · Social posts · instagram/ })).toContainText("Prepare for you (L2)");
});
