import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

const day = (offset: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));

test("The Daily Grow: the morning page says what is missing, then shows yesterday's sample numbers", async ({ browser }) => {
  test.setTimeout(120_000);
  const stamp = Date.now();
  const page = await onboard(browser, `daily-${stamp}@example.test`, "Daily Works", "Main");

  // A new business: nothing waits, no numbers yet, and no number is shown as 0.
  await openPage(page, "The Daily Grow");
  await expect(page.getByRole("heading", { level: 1, name: "The Daily Grow" })).toBeVisible();
  await expect(page.getByText("Your business on one page, every morning.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Nothing waits for you" })).toBeVisible();
  const yesterday = page.locator("#yesterday");
  await expect(yesterday.getByRole("heading", { name: "No numbers came in yet" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "A quiet morning" })).toBeVisible();
  // No number for yesterday: a "—" with its reason, and no change beside it.
  await expect(yesterday.getByText("Unavailable", { exact: false }).first()).toBeAttached();
  await expect(yesterday.getByText(/on the day before/)).toHaveCount(0);
  await expect(page.locator("#came-from")).toContainText("No orders from your own shop in this period.");
  await expect(page.getByRole("heading", { name: "No post went out" })).toBeVisible();
  // No post has its own link yet: the page says how to get sales post by post.
  await expect(page.locator("#post-sales").getByRole("heading", { name: "Give your posts their own links" })).toBeVisible();
  // The page by email each morning, to the person who asks for it.
  const byEmail = page.locator("#by-email");
  await expect(byEmail.getByRole("heading", { name: "Get The Daily Grow by email each morning" })).toBeVisible();
  const emailMe = byEmail.getByRole("button", { name: "Email it to me" });
  await hydrated(emailMe);
  await emailMe.click();
  await expect(byEmail.getByText("Done. Tomorrow morning's page comes to your inbox.")).toBeVisible();
  await expect(byEmail.getByRole("heading", { name: "The Daily Grow comes by email at 08:00" })).toBeVisible();
  await openPage(page, "Links & bio page");
  await expect(page.getByLabel("For a post (optional)")).toBeVisible();

  // A practice account's numbers for the last days: the sample page shows yesterday's.
  await openPage(page, "Connected accounts");
  await page.getByLabel("Display name").fill("Demo page");
  await page.getByLabel("Account ID").fill(`daily-${stamp}`);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  const account = page.getByRole("region", { name: "Demo page account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(-3));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await expect(account.getByText(/^Synced/)).toBeVisible();

  await openPage(page, "The Daily Grow");
  await page.getByRole("link", { name: "Show sample numbers" }).click();
  await page.waitForURL(/\/daily\?sample=1/);
  await expect(page.getByText("Sample numbers", { exact: true })).toBeVisible();
  await expect(yesterday.getByRole("heading", { name: "How the day went" })).toBeVisible();
  // One "Sample numbers" label at the top stands for every number on the page.
  await expect(yesterday.getByText("Demo data", { exact: true })).toHaveCount(0);
  await expect(yesterday.getByText(/Up [\d.,]+% on the day before|Down [\d.,]+% on the day before|Same as the day before/).first()).toBeVisible();
  await page.getByRole("link", { name: "Show real numbers" }).click();
  await expect(yesterday.getByRole("heading", { name: "No numbers came in yet" })).toBeVisible();
});
