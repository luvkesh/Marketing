import { expect, test } from "@playwright/test";

import { onboard } from "./helpers";

test("autonomy: raising a level shows what it unlocks and needs a second factor", async ({ browser }) => {
  const page = await onboard(browser, `autonomy-${Date.now()}@example.test`, "Trusting Co", "Main");
  await page.getByRole("link", { name: "Autonomy" }).click();
  await expect(page.getByText("No levels set: every agent action is L1 Advisory")).toBeVisible();

  await page.getByLabel("Applies to").selectOption({ label: "All brands" });
  await page.getByLabel("Department", { exact: true }).selectOption({ label: "Organic social" });
  await page.getByLabel("Level", { exact: true }).selectOption({ label: "L3 Approval-based" });
  await page.getByRole("button", { name: "Preview" }).click();

  const preview = page.getByRole("region", { name: "Preview" });
  const publish = preview.getByRole("row", { name: /content\.publish/ });
  await expect(publish).toContainText("All brands · Organic social · every channel");
  await expect(publish).toContainText("L1 · Recommend only");
  await expect(publish).toContainText("L3 · Run after approval");
  await expect(publish.getByText("Unlocks")).toBeVisible();
  await expect(preview.getByRole("row", { name: /whatsapp\.broadcast/ })).toBeVisible();

  // The box must be ticked; then MFA step-up before anything is saved.
  await preview.getByLabel("Reason").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Raise to L3" }).click();
  await expect(preview.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await preview.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  // Back on the same preview.
  await expect(preview.getByRole("row", { name: /content\.publish/ })).toBeVisible();
  await preview.getByLabel("Reason").fill("Pilot with approvals");
  await preview.getByRole("checkbox").check();
  await preview.getByRole("button", { name: "Raise to L3" }).click();
  await expect(page.getByText("Level saved: L3.")).toBeVisible();
  const current = page.getByRole("region", { name: "Current levels" });
  await expect(current.getByRole("row", { name: /All brands · Organic social · every channel · every action/ })).toContainText(
    "L3 Approval-based",
  );

  // Lowering one channel needs no acknowledgement.
  await page.getByLabel("Applies to").selectOption({ label: "This brand (Main)" });
  await page.getByLabel("Department", { exact: true }).selectOption({ label: "Organic social" });
  await page.getByLabel("Channel", { exact: true }).fill("instagram");
  await page.getByLabel("Level", { exact: true }).selectOption({ label: "L2 Assisted" });
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(preview.getByRole("row", { name: /content\.publish/ })).toContainText("L2 · Prepare for a person");
  await expect(preview.getByRole("checkbox")).toHaveCount(0);
  await preview.getByLabel("Reason").fill("Instagram needs a person");
  await preview.getByRole("button", { name: "Save L2" }).click();
  await expect(page.getByText("Level saved: L2.")).toBeVisible();
  await expect(current.getByRole("row", { name: /Main · Organic social · instagram/ })).toContainText("L2 Assisted");
});
