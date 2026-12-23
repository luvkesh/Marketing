import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const POLICY = `# Cancellation and refunds

Domestic flight bookings can be cancelled from the Trips page. Refunds for cancelled
bookings go back to the original payment method within 7 working days, minus the
airline's cancellation fee.

## रद्दीकरण नीति

घरेलू उड़ान की बुकिंग ट्रिप्स पेज से रद्द की जा सकती है। रिफंड सात कार्य दिवसों में मूल भुगतान माध्यम पर लौटता है।
`;

test("knowledge: upload, scan, search and download a document", async ({ browser }) => {
  const page = await onboard(browser, `kn-${Date.now()}@example.test`, "Knowledge Co", "Main");
  await openPage(page, "Knowledge");
  await expect(page.getByText("No documents yet")).toBeVisible();

  await page.getByLabel("Title (optional)").fill("Refund policy");
  await page.getByLabel("File").setInputFiles({
    name: "refund-policy.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(POLICY, "utf8"),
  });
  await page.getByRole("button", { name: "Upload" }).click();
  await expect(page.getByText("Uploaded, checked and searchable.")).toBeVisible({ timeout: 30_000 });
  const row = page.getByRole("row").filter({ hasText: "Refund policy" });
  await expect(row.getByText("Ready", { exact: true })).toBeVisible();
  // Local runs have no malware scanner, and the list says so rather than implying "clean".
  // On phones the virus check shows under the status too: the copy for the other size is hidden.
  await expect(row.getByText("Not checked (local setup)").filter({ visible: true })).toBeVisible();

  // Downloads are short-lived signed links to the stored object.
  const href = await row.getByRole("link", { name: "Download" }).getAttribute("href");
  const download = await page.request.get(href!, { maxRedirects: 0 });
  expect(download.status()).toBe(303);
  expect(download.headers()["location"]).toContain("X-Amz-Signature=");

  await page.getByRole("link", { name: "Search", exact: true }).click();
  await page.getByLabel("Search", { exact: true }).fill("refund cancelled bookings");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "Refund policy" }).first()).toBeVisible();
  await expect(page.getByText("searched by words only (local setup)")).toBeVisible();

  // A file whose bytes are not what its name claims is refused before anything reads it.
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await page.getByLabel("File").setInputFiles({
    name: "brochure.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("MZ this is not a pdf", "utf8"),
  });
  await page.getByRole("button", { name: "Upload" }).click();
  await expect(page.getByText("The file was refused. The list says why.")).toBeVisible({ timeout: 30_000 });
});

test("knowledge: confirm and retract a verified fact", async ({ browser }) => {
  const page = await onboard(browser, `facts-${Date.now()}@example.test`, "Facts Co", "Main");
  await openPage(page, "Knowledge");
  await page.getByRole("link", { name: "Facts", exact: true }).click();
  await expect(page.getByText("No confirmed facts yet")).toBeVisible();

  await page.getByLabel("Short name").fill("founded_year");
  await page.getByLabel("Value").fill("2006");
  await page.getByLabel("Source (optional)").fill("Company registration certificate");
  await page.getByRole("button", { name: "Confirm fact" }).click();
  await expect(page.getByText("founded_year confirmed (version 1).")).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: "founded_year" });
  await expect(row.getByText("2006")).toBeVisible();

  await page.getByLabel("Short name").fill("founded_year");
  await page.getByLabel("Value").fill("2007");
  await page.getByRole("button", { name: "Confirm fact" }).click();
  await expect(page.getByText("founded_year confirmed (version 2).")).toBeVisible();
  await expect(row.getByText("2007")).toBeVisible();
  await expect(row.getByText("v2")).toBeVisible();

  // Retracting removes the fact from what agents may use; the row disappears.
  await row.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("No confirmed facts yet")).toBeVisible();
});
