import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Allow-listed for the admin API in playwright.config.ts (MOS_PLATFORM_ADMIN_SUBJECTS). */
const OPERATOR = "operator@platform.test";

async function adminSignIn(page: Page, email: string): Promise<void> {
  await page.goto("/admin");
  await page.waitForURL("**/auth/dev?admin=1");
  await expect(page.getByRole("heading", { name: "Platform admin sign-in" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/admin");
}

test("platform admin: only operators get in, and a suspended organization is closed until resumed", async ({
  browser,
}) => {
  const stamp = Date.now();
  const name = `Lapsed Travel ${stamp}`;
  const ownerEmail = `lapsed-${stamp}@example.test`;
  const owner = await onboard(browser, ownerEmail, name, "Main");
  const home = owner.url();

  // Being signed in to the product is no way in, and neither is an admin sign-in by a member.
  await adminSignIn(owner, ownerEmail);
  await expect(owner.getByText("This account is not a platform admin.")).toBeVisible();
  await owner.getByRole("button", { name: "Sign out of admin" }).click();
  await owner.goto(home);
  await expect(owner).toHaveURL(home);

  const admin = await (await browser.newContext()).newPage();
  await adminSignIn(admin, OPERATOR);
  await admin.getByLabel("Name or ID").fill(name);
  await admin.getByRole("button", { name: "Search" }).click();
  const row = admin.getByRole("row", { name });
  await expect(row.getByText("Active", { exact: true })).toBeVisible();
  await expect(row.getByText("1 brand · 1 member")).toBeVisible();
  await expect(row.getByText("Unlimited")).toBeVisible();

  // The business's own page: details, people and the audit trail, and suspend or resume there.
  await row.getByRole("link", { name }).click();
  await expect(admin.getByRole("heading", { name, level: 1 })).toBeVisible();
  await admin.getByRole("link", { name: "People" }).click();
  await expect(admin.getByRole("row", { name: ownerEmail })).toBeVisible();
  await admin.getByRole("link", { name: "Overview" }).click();

  await admin.getByLabel(`Reason to suspend ${name}`).fill("Unpaid invoices");
  await admin.getByRole("button", { name: "Suspend" }).click();
  await expect(admin.getByText(/^Suspended\. Its members are shut out/)).toBeVisible();
  await admin.reload();
  await expect(admin.getByText("Suspended", { exact: true })).toBeVisible();

  // The owner is shut out and told why; the organization is listed but cannot be opened.
  await owner.goto(home);
  await owner.waitForURL("**/o?notice=suspended");
  await expect(owner.getByText("That organization is suspended")).toBeVisible();
  await expect(owner.getByRole("link", { name })).toHaveCount(0);
  await expect(owner.getByText(name, { exact: true })).toBeVisible();

  await admin.getByLabel(`Reason to resume ${name}`).fill("Paid in full");
  await admin.getByRole("button", { name: "Resume" }).click();
  await expect(admin.getByText(/^Resumed\./)).toBeVisible();

  // The operator sees both changes in the business's audit trail, with the reasons.
  await admin.getByRole("link", { name: "Audit trail" }).click();
  await expect(admin.getByText("reason: Paid in full")).toBeVisible();
  await expect(admin.getByText("reason: Unpaid invoices")).toBeVisible();

  // Back in, and both changes are in the organization's own audit log, by the platform.
  await owner.goto(home);
  await expect(owner).toHaveURL(home);
  await openPage(owner, "Activity history");
  for (const action of ["Organization suspended", "Organization resumed"]) {
    await expect(owner.getByText(action, { exact: true })).toBeVisible();
  }
});

test("platform admin: every video is listed with its files, and a member of a business cannot see them", async ({
  browser,
}) => {
  const admin = await (await browser.newContext()).newPage();
  await adminSignIn(admin, OPERATOR);
  await admin.getByRole("link", { name: "Videos" }).click();
  await admin.waitForURL("**/admin/videos");
  await expect(admin.getByRole("heading", { name: "Videos", level: 1 })).toBeVisible();
  // This setup has no videos bucket: the page says why there is no file, and lists the lessons.
  await expect(admin.getByText("No files to download right now")).toBeVisible();
  const list = admin.getByRole("region", { name: "Videos" });
  await expect(list.getByText("The AI marketing director course")).toBeVisible();
  await expect(list.getByRole("rowheader", { name: /^Chapter 1 · Lesson 1 You are the marketing director now/ })).toBeVisible();
  await expect(list.getByText("Not made yet")).not.toHaveCount(0);
  const missing = await admin.request.get("/admin/videos/file?video=academy-director-mindset&language=en&format=uhd");
  expect(missing.status()).toBe(404);

  const member = await (await browser.newContext()).newPage();
  await adminSignIn(member, `member-${Date.now()}@example.test`);
  await member.goto("/admin/videos");
  await expect(member.getByText("This account is not a platform admin.")).toBeVisible();
});
