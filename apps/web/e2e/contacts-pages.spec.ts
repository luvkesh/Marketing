import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

// The list showed the newest 100 contacts and nothing said the rest existed.
test("contacts: a list longer than one page says so and reaches the older ones", async ({ browser }) => {
  const page = await onboard(browser, `pages-${Date.now()}@example.test`, "Lists Co", "Main");
  await openPage(page, "Contacts");
  await page.waitForURL(/\/contacts$/);
  const rows = Array.from({ length: 105 }, (_, i) => `person${String(i).padStart(3, "0")}@example.test`);
  await hydrated(page.getByRole("button", { name: "Import a file" }));
  await page.getByRole("button", { name: "Import a file" }).click();
  const file = page.getByRole("dialog", { name: "Import a CSV file" });
  await file.getByLabel("CSV file", { exact: true }).setInputFiles({
    name: "contacts.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(`email\n${rows.join("\n")}\n`),
  });
  await file.getByLabel("Sample contacts, for trying the simulated email provider").check();
  await file.getByRole("button", { name: "Import" }).click();
  await expect(file.getByText("Imported 105 rows.")).toBeVisible();
  await page.reload();
  // Sample contacts are listed apart from real ones, as they are counted (rule 8).
  await page.getByTestId("contacts-demo").click();
  await page.waitForURL(/data=demo/);

  const pages = page.getByTestId("contacts-pages");
  const list = page.getByTestId("contacts").locator(":scope > li");
  await expect(pages).toContainText("Contacts 1 to 100 of 105, newest first.");
  await expect(list).toHaveCount(100);
  await expect(pages.getByRole("link", { name: "Newer contacts" })).toHaveCount(0);

  await pages.getByRole("link", { name: "Older contacts" }).click();
  await expect(pages).toContainText("Contacts 101 to 105 of 105, newest first.");
  await expect(list).toHaveCount(5);
  await expect(pages.getByRole("link", { name: "Older contacts" })).toHaveCount(0);
  await pages.getByRole("link", { name: "Newer contacts" }).click();
  await expect(list).toHaveCount(100);
});
