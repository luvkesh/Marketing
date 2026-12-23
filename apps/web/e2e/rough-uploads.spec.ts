import { expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

// A 1×1 PNG: the API reads the real bytes, so the file must be a genuine image.
const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

/** Every POST to another origin (the storage's presigned upload) fails, as a dropped connection would. */
async function storageDown(page: Page): Promise<void> {
  const origin = new URL(page.url()).origin;
  await page.route("**/*", (route) =>
    route.request().method() === "POST" && new URL(route.request().url()).origin !== origin ? route.abort() : route.continue(),
  );
}

test("uploads: a file that never reaches storage leaves no empty card (t5-1)", async ({ browser }) => {
  const page = await onboard(browser, `rough-up-${Date.now()}@example.test`, "Rough Uploads Co", "Main");
  await openPage(page, "Media library");
  await storageDown(page);
  await hydrated(page.getByRole("button", { name: "Upload", exact: true }));
  await page.getByLabel("Title", { exact: true }).first().fill("Sent nowhere");
  await page.getByLabel("Image", { exact: true }).setInputFiles({ name: "p.png", mimeType: "image/png", buffer: PIXEL });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(page.getByText("The file could not be sent to storage. Try again.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Upload", exact: true })).toBeEnabled();
  await page.unroute("**/*");
  await page.reload();
  await expect(page.getByTestId("asset").filter({ hasText: "Sent nowhere" })).toHaveCount(0);
});

test("uploads: the button comes back with a message when the server cannot be reached (t5-2, t1-8, t5-3)", async ({ browser }) => {
  const page = await onboard(browser, `rough-kn-${Date.now()}@example.test`, "Rough Knowledge Co", "Main");
  await openPage(page, "Knowledge");
  const upload = page.getByRole("button", { name: "Upload" });
  await hydrated(upload);
  // The page's own server actions fail, as on a dropped connection or a server restart.
  await page.route("**/knowledge", (route) => (route.request().method() === "POST" ? route.abort() : route.continue()));
  await page.getByLabel("File").setInputFiles({ name: "ok.md", mimeType: "text/markdown", buffer: Buffer.from("# Hello\n") });
  await upload.click();
  await expect(page.getByText("Could not reach the server. Check your connection and try again.")).toBeVisible({ timeout: 30_000 });
  await expect(upload).toBeEnabled();

  // Storage refusing the file: no "Waiting for the file" row stays in the list.
  await page.unroute("**/knowledge");
  await storageDown(page);
  await page.getByLabel("Title (optional)").fill("Never sent");
  await page.getByLabel("File").setInputFiles({ name: "ok.md", mimeType: "text/markdown", buffer: Buffer.from("# Hello\n") });
  await upload.click();
  await expect(page.getByText("The file could not be sent to storage. Try again.")).toBeVisible({ timeout: 30_000 });
  await page.unroute("**/*");
  await page.reload();
  await expect(page.getByRole("row").filter({ hasText: "Never sent" })).toHaveCount(0);
});

test("imports: a CSV file over the limit is said beside the field, not a crash page (t6-5, t5-5)", async ({ browser }) => {
  const page = await onboard(browser, `rough-csv-${Date.now()}@example.test`, "Rough CSV Co", "Main");
  await openPage(page, "Contacts");
  await hydrated(page.getByRole("button", { name: "Import a file" }));
  await page.getByRole("button", { name: "Import a file" }).click();
  const sheet = page.getByRole("dialog", { name: "Import a CSV file" });
  const rows = Array.from({ length: 90_000 }, (_, i) => `person${i}@example.test,Person ${i},vip`).join("\n");
  await sheet.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "big.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(`email,name,tags\n${rows}\n`),
  });
  await expect(sheet.getByText(/This file is [\d.]+ MB; a file can be up to 2 MB\. Split it/)).toBeVisible();
  await sheet.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Something went wrong")).toHaveCount(0);
  await expect(sheet.getByText(/^Imported/)).toHaveCount(0);
});
