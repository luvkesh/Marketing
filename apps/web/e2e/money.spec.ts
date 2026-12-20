import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { onboard, openPage } from "./helpers";

const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

test("money: on sample data every number names its model and window, and real numbers stay empty", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const page = await onboard(browser, `money-${stamp}@example.test`, "Money Co", "Main");

  // Nothing yet: every ratio says why it is not shown, never zero.
  await openPage(page, "Money");
  await expect(page.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
  const totals = page.getByRole("region", { name: "Last 30 days" });
  await expect(totals.getByTestId("money-mer")).toContainText("No ad spend was recorded for these days.");

  // A simulated Meta Ads account's own campaign spent over the last month (demo data).
  await openPage(page, "Connected accounts");
  await page.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await page.getByLabel("Display name").fill("Paid social");
  await page.getByLabel("Account ID").fill(`act-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText(/"Paid social" connected\./)).toBeVisible();
  const account = page.getByRole("region", { name: "Paid social account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(-31));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced/)).toBeVisible();

  // Sample orders, with Meta ad clicks among their visits.
  await openPage(page, "Sales");
  const sample = page.getByRole("region", { name: "Sample orders" });
  await sample.getByRole("button", { name: "Add sample orders" }).click();
  await expect(sample.getByText(/^Added \d+ sample orders and \d+ sample leads\.$/)).toBeVisible({ timeout: 30_000 });

  // Real numbers are still empty: sample data never mixes in.
  await openPage(page, "Money");
  await expect(totals.getByTestId("money-spend")).toContainText("No ad spend was recorded for these days.");
  await page.getByRole("link", { name: "Show sample numbers" }).click();
  const shown = page.getByRole("region", { name: "Last 30 days" });
  await expect(shown.getByText("Demo data", { exact: true }).first()).toBeVisible();
  await expect(shown.getByTestId("money-spend")).toContainText(/₹[\d,]+\.\d\d/);
  await expect(shown.getByTestId("money-sales")).toContainText(/₹[\d,]+\.\d\d/);
  await expect(shown.getByTestId("money-mer")).toContainText(/[\d.]+×/);
  await expect(shown.getByText("Sales for every ₹1 of all marketing")).toBeVisible();
  await expect(shown.getByText("Cost to win a new customer")).toBeVisible();
  // AI use is real money: sample numbers never count it.
  await expect(shown.getByTestId("money-ai")).toContainText("Sample numbers count no AI use");
  await expect(shown.getByText("Left after costs")).toBeVisible();

  // Every number names its model and window.
  const provenance = page.getByTestId("provenance");
  const count = await provenance.count();
  expect(count).toBeGreaterThan(8);
  for (let i = 0; i < count; i++) await expect(provenance.nth(i)).toContainText(/\d{1,2} \w{3} \d{4} – \d{1,2} \w{3} \d{4}/);
  const roas = page.getByRole("region", { name: "Sales for every ₹1 spent on ads" });
  await expect(roas.getByTestId("roas-last_touch-meta_ads")).toContainText(/[\d.]+×/);
  await expect(roas.getByTestId("roas-last_touch-meta_ads")).toContainText("Last visit · visits up to 30 days before each order");
  await expect(roas.getByTestId("roas-first_touch-all")).toContainText("First visit");

  // Each figure beside the same one for the 30 days before, with the change in words.
  const compared = page.getByRole("region", { name: "Compared with the 30 days before" });
  await expect(compared.getByTestId("compare-sales:INR")).toContainText(/₹[\d,]+\.\d\d/);
  await expect(compared.getByTestId("compare-sales:INR").getByTestId("change")).toContainText(
    /Up [\d.]+%|Down [\d.]+%|No change|No comparison/,
  );
  await expect(compared.getByTestId("compare-spend:INR").getByTestId("change")).toBeVisible();

  // Profit by campaign: the sample spend is on the account's own campaign, in no campaign of ours.
  const byCampaign = page.getByRole("region", { name: "Profit by campaign" });
  await expect(byCampaign.getByText("Demo data").first()).toBeVisible();
  await expect(byCampaign.getByText("Ads not in a campaign", { exact: true })).toBeVisible();
  await expect(byCampaign.getByTestId("campaign-line").first()).toContainText(/₹[\d,]+\.\d\d/);
  await expect(byCampaign.getByTestId("campaign-line").first()).toContainText("These ads belong to no campaign");
  await byCampaign.getByRole("link", { name: "First visit" }).click();
  await page.waitForURL(/model=first_touch/);
  await expect(page.getByRole("region", { name: "Profit by campaign" }).getByText("First visit", { exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );

  // The whole page as a spreadsheet, sample numbers marked in its name.
  const downloading = page.waitForEvent("download");
  await page.getByTestId("money-export").click();
  const file = await downloading;
  expect(file.suggestedFilename()).toMatch(/^money-\d{4}-\d\d-\d\d-to-\d{4}-\d\d-\d\d-demo\.csv$/);
  const csv = readFileSync(await file.path(), "utf8");
  expect(csv.split("\r\n")[0]).toMatch(/^section,figure,currency,/);
  expect(csv).toContain("by_campaign,Ads not in a campaign,INR,");

  // Another window keeps the demo realm.
  await page.getByRole("link", { name: "7 days" }).click();
  await expect(page.getByRole("region", { name: "Last 7 days" }).getByText("Demo data", { exact: true }).first()).toBeVisible();
});
