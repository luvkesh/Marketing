import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/** No worker runs here: build the queued export as the worker would. */
function buildExport(page: Page): void {
  const match = /\/o\/([^/]+)\/b\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  execFileSync("uv", ["run", "python", "-m", "tests.e2e_build_export", match[1]!], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
}

test("data export: an owner confirms a second factor, the export is made, and downloads it", async ({ browser }) => {
  const email = `export-${Date.now()}@example.test`;
  const page = await onboard(browser, email, "Archive Co", "Main");
  await page.getByRole("link", { name: "Export & delete" }).click();
  await expect(page.getByRole("heading", { name: "Export and deletion", exact: true })).toBeVisible();
  await expect(page.getByText("No exports yet.")).toBeVisible();

  // Asking needs a recent sign-in with a second factor; nothing is queued without one.
  const card = page.getByRole("region", { name: "New export" });
  await card.getByRole("button", { name: "Export all data" }).click();
  await expect(card.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await expect(page.getByText("No exports yet.")).toBeVisible();
  await card.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL("**/export");

  await card.getByRole("button", { name: "Export all data" }).click();
  await expect(page.getByText(/^Export queued\./)).toBeVisible();
  const exports = page.getByRole("region", { name: "Exports" });
  await expect(exports.getByText("Queued")).toBeVisible();
  await expect(exports.getByText(`by ${email}`)).toBeVisible();
  await expect(card.getByText("An export is being made.")).toBeVisible();
  await expect(card.getByRole("button", { name: "Export all data" })).toHaveCount(0);

  // The page refreshes itself while the export is being made.
  buildExport(page);
  await expect(exports.getByText("Ready")).toBeVisible({ timeout: 15_000 });
  await expect(exports.getByText(/records$/)).toBeVisible();
  await expect(card.getByRole("button", { name: "Export all data" })).toBeVisible();

  const downloading = page.waitForEvent("download");
  await exports.getByRole("button", { name: "Download" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(/^export-\d{4}-\d{2}-\d{2}-[0-9a-f-]+\.zip$/);
  const file = readFileSync((await download.path())!);
  expect(file.subarray(0, 4).toString("latin1")).toBe("PK\u0003\u0004");
  expect(file.includes(Buffer.from("manifest.json"))).toBe(true);

  // Asked, made and downloaded are all in the audit log.
  await page.getByRole("link", { name: "Audit log" }).click();
  for (const action of ["data_export.requested", "data_export.ready", "data_export.downloaded"]) {
    await expect(page.getByText(action, { exact: true })).toBeVisible();
  }
});

test("deletion: an owner schedules it after a second factor, everyone is told, and it can be cancelled", async ({
  browser,
}) => {
  const page = await onboard(browser, `delete-${Date.now()}@example.test`, "Sunset Co", "Main");
  await page.getByRole("link", { name: "Export & delete" }).click();
  const card = page.getByRole("region", { name: "Delete this organization" });
  const banner = page.getByRole("region", { name: "Scheduled deletion" });
  await expect(page.getByLabel("Pause status: Agents can act")).toBeVisible();

  // The name must match.
  await card.getByLabel(/Type the organization's name/).fill("Sunset Company");
  await card.getByRole("button", { name: "Delete organization" }).click();
  await expect(card.getByText("Type the organization's name exactly as shown to confirm.")).toBeVisible();

  // Then a recent second factor; nothing happens without one.
  await card.getByLabel(/Type the organization's name/).fill("sunset co");
  await card.getByRole("button", { name: "Delete organization" }).click();
  await expect(card.getByText("Confirm it's you with your second factor, then save again. Nothing was changed.")).toBeVisible();
  await expect(banner).toHaveCount(0);
  await card.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL("**/export");

  await card.getByLabel(/Type the organization's name/).fill("Sunset Co");
  await card.getByLabel("Reason (optional)").fill("Closing the pilot");
  await card.getByRole("button", { name: "Delete organization" }).click();
  await expect(page.getByText("Deletion scheduled. Everything in this organization is paused now.")).toBeVisible();
  await expect(card.getByText("This organization will be deleted in 30 days. Everything is paused until then.")).toBeVisible();
  await expect(card.getByText(/Reason: Closing the pilot/)).toBeVisible();
  await expect(page.getByLabel("Pause status: Paused: whole organization")).toBeVisible();

  // Every page says so.
  await page.getByRole("link", { name: "Home" }).click();
  await expect(banner.getByText("This organization will be deleted in 30 days.", { exact: false })).toBeVisible();
  await banner.getByRole("link", { name: "Review or cancel the deletion" }).click();

  await card.getByRole("button", { name: "Keep this organization" }).click();
  await expect(page.getByText("Deletion cancelled. The organization stays paused until someone releases the pause.")).toBeVisible();
  await expect(banner).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Delete organization" })).toBeVisible();
  // Work does not restart by itself.
  await expect(page.getByLabel("Pause status: Paused: whole organization")).toBeVisible();
});
