import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

test("claims: evidence is required before sending, and a lone writer approves only with the tick", async ({ browser }) => {
  const page = await onboard(browser, `claims-${Date.now()}@example.test`, "Claims Co", "Main");
  await openPage(page, "Approved statements");
  await page.getByLabel("Statement", { exact: true }).fill("India's most trusted travel app");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Statement saved as a draft.")).toBeVisible();
  const claim = page.getByTestId("claim").filter({ hasText: "most trusted travel app" });
  await expect(claim.getByText("evidence missing")).toBeVisible();

  // Sent without evidence it would wait where nobody can edit or approve it.
  await claim.getByRole("button", { name: "Send for approval" }).click();
  await expect(claim.getByText("Add evidence, or tick that there is none, before sending it for approval.", { exact: false })).toBeVisible();

  await claim.getByText("Edit", { exact: true }).click();
  await claim.getByLabel("Evidence", { exact: true }).fill("https://example.test/survey-2026\nstudy: Traveller survey 2026 — 2,000 respondents");
  await claim.getByRole("button", { name: "Where and when it applies" }).click();
  await claim.getByLabel("Countries (optional)").fill("in");
  await claim.getByRole("button", { name: "Save changes" }).click();
  await expect(claim.getByText("Countries: IN")).toBeVisible();
  await claim.getByRole("button", { name: "Send for approval" }).click();
  await expect(page.getByText("Sent for approval.", { exact: true })).toBeVisible();
  await expect(claim.getByText("Waiting for approval")).toBeVisible();
  await expect(claim.getByText("Traveller survey 2026")).toBeVisible();
  // The writer is the only approver in this team of one (ADR-030): Approve behind the tick, no Reject.
  await expect(claim.getByRole("button", { name: "Reject" })).toHaveCount(0);
  await claim.getByLabel("I wrote this myself and I'm the only approver").check();
  await claim.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Statement approved. Your content may use it now.")).toBeVisible();
  await expect(claim.getByText("Self-approved")).toBeVisible();
});

test("products: exact money, margins and CSV import", async ({ browser }) => {
  const page = await onboard(browser, `catalog-${Date.now()}@example.test`, "Catalog Co", "Main");
  await openPage(page, "Products");
  // Each product row has its own Edit fields with the same labels: fill the Add form's.
  const add = page.getByRole("region", { name: "Add a product" });
  await add.getByLabel("SKU").fill("DEL-GOA");
  await add.getByLabel("Name", { exact: true }).fill("Delhi to Goa weekend");
  await add.getByLabel("Price").fill("12,999.50");
  await add.getByLabel("Your cost").fill("9999");
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText("Delhi to Goa weekend added.")).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: "DEL-GOA" });
  await expect(row.getByText("₹12,999.50")).toBeVisible();
  // (1299950 - 999900) / 1299950 = 23.08%
  await expect(row.getByText("23.08%")).toBeVisible();

  await add.getByLabel("Price").fill("10.005");
  await add.getByLabel("SKU").fill("BAD");
  await add.getByLabel("Name", { exact: true }).fill("Bad price");
  await page.getByRole("button", { name: "Add product" }).click();
  await expect(page.getByText("The price has more decimals than INR allows.")).toBeVisible();

  const bad = "sku,name,price\nBOM-DXB,Mumbai to Dubai,24999\nBOM-DXB,Duplicate,1\n";
  await page.getByLabel("CSV file").setInputFiles({ name: "bad.csv", mimeType: "text/csv", buffer: Buffer.from(bad) });
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("The file was rejected and nothing was imported.")).toBeVisible();
  await expect(page.getByText("Line 3: the product code BOM-DXB is in the file twice")).toBeVisible();

  const good = "sku,name,price,unit_cost,availability\nBOM-DXB,Mumbai to Dubai,24999,,in_stock\nDEL-GOA,Delhi to Goa weekend,13499,9999,limited\n";
  await page.getByLabel("CSV file").setInputFiles({ name: "good.csv", mimeType: "text/csv", buffer: Buffer.from(good) });
  await page.getByRole("button", { name: "Import" }).click();
  await expect(page.getByText("Imported: 1 new, 1 updated.")).toBeVisible();
  // Missing cost is unavailable, never a 100% margin.
  await expect(page.getByRole("row").filter({ hasText: "BOM-DXB" }).getByText("Not available: your cost not set")).toBeVisible();
  await expect(row.getByText("₹13,499.00")).toBeVisible();

  await row.getByRole("button", { name: "Archive" }).click();
  await expect(page.getByText("Product archived.", { exact: false })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "DEL-GOA" }).getByRole("button", { name: "Restore" })).toBeVisible();
});

test("audiences: sensitive attributes are refused", async ({ browser }) => {
  const page = await onboard(browser, `aud-${Date.now()}@example.test`, "Audience Co", "Main");
  await openPage(page, "Customer groups");
  await page.getByLabel("Name", { exact: true }).fill("Weekend explorers");
  await page.getByLabel("Places").fill("Mumbai, Pune");
  await page.getByLabel("Notes").fill("Mostly Hindu families");
  await page.getByRole("button", { name: "Save group" }).click();
  await expect(page.getByText(/Customer groups cannot use sensitive personal details/)).toBeVisible();
  await expect(page.getByText('Notes: "Hindu" is about religion. Leave it out.')).toBeVisible();

  await page.getByLabel("Notes").fill("Young professionals who travel on long weekends");
  await page.getByRole("button", { name: "Save group" }).click();
  await expect(page.getByText('Customer group "Weekend explorers" saved.')).toBeVisible();
  await expect(page.locator("dd", { hasText: "Mumbai, Pune" })).toBeVisible();
});
