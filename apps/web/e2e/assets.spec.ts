import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

// A 1×1 PNG: the API reads the real bytes, so the file must be a genuine image.
const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

test("assets: upload, license, filter and generate without paying twice", async ({ browser }) => {
  const page = await onboard(browser, `assets-${Date.now()}@example.test`, "Assets Co", "Main");
  await openPage(page, "Media library");
  await expect(page.getByText("No files yet")).toBeVisible();

  // Upload: checked like every file, and unusable until it has a licence.
  await page.getByLabel("Title", { exact: true }).first().fill("Goa beach");
  await page.getByLabel("Tags (optional)").first().fill("Goa, beach");
  await page.getByLabel("Image", { exact: true }).setInputFiles({ name: "goa.png", mimeType: "image/png", buffer: PIXEL });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(page.getByText("Uploaded and checked.")).toBeVisible({ timeout: 30_000 });
  const beach = page.getByTestId("asset").filter({ hasText: "Goa beach" });
  await expect(beach.getByText("No right to use")).toBeVisible();
  await expect(beach.getByText("#goa #beach")).toBeVisible();
  await expect(beach.getByRole("img", { name: "Goa beach" })).toBeVisible();

  // A stock licence that has already ended shows as expired.
  await beach.getByRole("link", { name: "Goa beach" }).click();
  await expect(page.getByTestId("asset-version")).toHaveCount(1);
  await expect(page.getByTestId("asset-version").getByText("Uploaded", { exact: true })).toBeVisible();
  await page.getByText("Record the right to use").click();
  await page.getByLabel("How you have the right").selectOption("licensed");
  await page.getByLabel("Who licenses it to you").fill("Stock Co");
  await page.getByLabel("Terms").fill("Social and web, India");
  await page.getByLabel("Last day").fill("2020-01-31");
  await page.getByRole("button", { name: "Save right to use" }).click();
  await expect(page.getByText("Right to use saved.")).toBeVisible();
  await expect(page.getByText("Right to use ended")).toBeVisible();

  await page.getByRole("main").getByRole("link", { name: "All files", exact: true }).click();
  await page.getByLabel("Right to use").selectOption("valid");
  await page.getByRole("button", { name: "Filter" }).click();
  await expect(page.getByText("No files match")).toBeVisible();
  await page.getByLabel("Right to use").selectOption("expired");
  await page.getByRole("button", { name: "Filter" }).click();
  await expect(page.getByTestId("asset").filter({ hasText: "Goa beach" })).toBeVisible();
  await page.getByRole("link", { name: "Clear" }).click();

  // Generation: costed and licensed; the same request again is not made or paid twice.
  await page.getByLabel("Title", { exact: true }).nth(1).fill("Misty hills");
  await page.getByLabel("Describe the image").fill("Misty hills at dawn, a small train");
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByText('Made "Misty hills". It is being checked like an upload.')).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Describe the image").fill("Misty hills at dawn, a small train");
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByText("Already made from the same request")).toBeVisible();
  await page.reload();
  const hills = page.getByTestId("asset").filter({ hasText: "Misty hills" });
  await expect(hills).toHaveCount(1);
  await expect(hills.getByText("Practice file: not for posting")).toBeVisible();
  await expect(hills.getByText(/Made with Practice pictures, shape 4:5, variation 0, \$0\.04/)).toBeVisible();
});
