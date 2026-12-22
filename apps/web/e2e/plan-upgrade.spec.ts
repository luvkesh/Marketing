import { expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

/** Allow-listed for the admin API in playwright.config.ts (MOS_PLATFORM_ADMIN_SUBJECTS). */
const OPERATOR = "operator@platform.test";

async function adminSignIn(page: Page): Promise<void> {
  await page.goto("/admin");
  await page.waitForURL("**/auth/dev?admin=1");
  await page.getByLabel("Email").fill(OPERATOR);
  await page.getByLabel("Authentication code").fill("123456");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/admin");
}

test("plan upgrade: the Super Admin asks for a plan on Plan & usage and the operator sees it", async ({ browser }) => {
  const stamp = Date.now();
  const name = `Upgrade Travel ${stamp}`;
  const owner = await onboard(browser, `upgrade-${stamp}@example.test`, name, "Main");

  await openPage(owner, "Plan & usage");
  // On the default unlimited plan every choice is smaller: "Change plan", not "Upgrade plan".
  await owner.getByRole("link", { name: "Change plan" }).click();
  const growth = owner.getByRole("group", { name: "Growth" });
  await expect(growth.getByText("₹5,999")).toBeVisible();
  await growth.getByRole("link", { name: "Choose Growth" }).click();

  const form = owner.getByRole("region", { name: "Choose Growth" });
  await expect(form).toBeVisible();
  await form.getByText(/^Yearly:/).click();
  await form.getByLabel("Anything we should know? (optional)").fill("Ads from January");
  await form.getByRole("button", { name: "Send request" }).click();
  // The page shows the request in place of the form.
  await expect(owner.getByText(/You asked for Growth \(yearly\)/)).toBeVisible();
  await expect(growth.getByText("Requested")).toBeVisible();

  // The operator sees what was asked for, on the list and on the business's page.
  const admin = await (await browser.newContext()).newPage();
  await adminSignIn(admin);
  await admin.getByLabel("Name or ID").fill(name);
  await admin.getByRole("button", { name: "Search" }).click();
  const row = admin.getByRole("row", { name });
  await expect(row.getByText("Wants Growth")).toBeVisible();
  await row.getByRole("link", { name }).click();
  await expect(admin.getByText(/Asked for Growth \(yearly\)/)).toBeVisible();
  await expect(admin.getByText("“Ads from January”")).toBeVisible();

  // Taken back, the ask is gone for both.
  await owner.getByRole("button", { name: "Take back the request" }).click();
  await expect(owner.getByText(/You asked for/)).toHaveCount(0);
  await expect(growth.getByRole("link", { name: "Choose Growth" })).toBeVisible();
  await admin.reload();
  await expect(admin.getByText(/Asked for Growth/)).toHaveCount(0);
});
