import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";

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
  await admin.getByRole("button", { name: "Show" }).click();
  const row = admin.getByRole("row", { name });
  await expect(row.getByText("Active", { exact: true })).toBeVisible();
  await expect(row.getByText("1 brand · 1 member")).toBeVisible();

  await row.getByLabel(`Reason to suspend ${name}`).fill("Unpaid invoices");
  await row.getByRole("button", { name: "Suspend" }).click();
  await expect(row.getByText(/^Suspended\. Its members are shut out/)).toBeVisible();
  await expect(row.getByText("Suspended", { exact: true })).toBeVisible();

  // The owner is shut out and told why; the organization is listed but cannot be opened.
  await owner.goto(home);
  await owner.waitForURL("**/o?notice=suspended");
  await expect(owner.getByText("That organization is suspended")).toBeVisible();
  await expect(owner.getByRole("link", { name })).toHaveCount(0);
  await expect(owner.getByText(name, { exact: true })).toBeVisible();

  await row.getByLabel(`Reason to resume ${name}`).fill("Paid in full");
  await row.getByRole("button", { name: "Resume" }).click();
  await expect(row.getByText(/^Resumed\./)).toBeVisible();
  await expect(row.getByText("Active", { exact: true })).toBeVisible();

  // Back in, and both changes are in the organization's own audit log, by the platform.
  await owner.goto(home);
  await expect(owner).toHaveURL(home);
  await owner.getByRole("link", { name: "Audit log" }).click();
  for (const action of ["org.suspended", "org.resumed"]) {
    await expect(owner.getByText(action, { exact: true })).toBeVisible();
  }
});
