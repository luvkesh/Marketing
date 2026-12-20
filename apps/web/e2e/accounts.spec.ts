import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { onboard } from "./helpers";

/**
 * Several accounts signed in at once, like Google's account switcher: up to five, each
 * business opened with the account that belongs to it, two tabs on two accounts at once.
 */
test.setTimeout(150_000);

// The browser is shared by every spec that runs after these: close what these tests open, so
// their pages (live updates, animations) do not keep running and slow the later specs.
const opened: BrowserContext[] = [];
test.afterEach(async () => {
  await Promise.all(opened.splice(0).map((context) => context.close().catch(() => undefined)));
});

async function openAccountMenu(page: Page) {
  await page.getByRole("button", { name: "Your account" }).click();
}

async function devSignIn(page: Page, email: string) {
  await expect(page.getByRole("heading", { name: "Add another account" })).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("two accounts, two businesses, one browser", async ({ browser }) => {
  const stamp = Date.now();
  const first = `first-${stamp}@accounts.test`;
  const second = `second-${stamp}@accounts.test`;
  const alpha = await onboard(browser, first, `Alpha ${stamp}`, "Alpha brand");
  opened.push(alpha.context());
  const alphaHome = alpha.url();

  // Add a second account from the account menu; the page it was on stays open as the first.
  await openAccountMenu(alpha);
  await alpha.getByRole("menuitem", { name: "Add another account" }).click();
  await devSignIn(alpha, second);
  await alpha.waitForURL(alphaHome);
  await expect(alpha.getByRole("heading", { level: 1 }).first()).toBeVisible();

  // The list shows both accounts; the second creates its own business.
  await alpha.goto("/o");
  await expect(alpha.getByText("2 accounts signed in")).toBeVisible();
  await expect(alpha.getByRole("group", { name: first })).toBeVisible();
  await expect(alpha.getByRole("group", { name: second }).getByText("No businesses yet.")).toBeVisible();
  await alpha.getByLabel("Owned by").selectOption({ label: second });
  await alpha.getByLabel("Company name").fill(`Beta ${stamp}`);
  await alpha.getByLabel("First brand").fill("Beta brand");
  await alpha.getByRole("button", { name: "Create organization" }).click();
  await alpha.waitForURL("**/setup");
  const betaHome = alpha.url().replace(/\/setup$/, "/home");

  // Two tabs, two accounts: each business opens with its own account.
  const beta = await alpha.context().newPage();
  await beta.goto(betaHome);
  await alpha.goto(alphaHome);
  await openAccountMenu(beta);
  await expect(beta.getByRole("menu").getByText(second, { exact: true })).toBeVisible();
  await beta.keyboard.press("Escape");
  await openAccountMenu(alpha);
  await expect(alpha.getByRole("menu").getByText(first, { exact: true }).first()).toBeVisible();

  // The switcher lists the other account's business and opens it.
  await alpha.getByRole("menuitem", { name: new RegExp(`Beta ${stamp}`) }).click();
  await alpha.waitForURL((url) => url.pathname === new URL(betaHome).pathname);

  // Signing out of one account keeps the other.
  await openAccountMenu(alpha);
  await alpha.getByRole("menuitem", { name: `Sign out of this account` }).click();
  await alpha.waitForURL("**/o");
  await expect(alpha.getByText(`Signed in as ${first}`)).toBeVisible();
  await expect(alpha.getByRole("link", { name: new RegExp(`Alpha ${stamp}`) })).toBeVisible();
  await expect(alpha.getByRole("link", { name: new RegExp(`Beta ${stamp}`) })).toHaveCount(0);
  await alpha.goto(alphaHome);
  await expect(alpha.getByRole("button", { name: "Your account" })).toBeVisible();
});

test("at most five accounts at once", async ({ browser }) => {
  const stamp = Date.now();
  const context = await browser.newContext();
  opened.push(context);
  const page = await context.newPage();
  for (let n = 0; n < 5; n++) {
    await page.goto(n === 0 ? "/auth/login?returnTo=/o" : "/auth/login?add=1&returnTo=/o");
    await page.getByLabel("Email").fill(`five-${n}-${stamp}@accounts.test`);
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL("**/o");
  }
  await expect(page.getByText("5 accounts signed in")).toBeVisible();
  await expect(page.getByRole("link", { name: "Add another account" })).toHaveCount(0);
  await expect(page.getByText("5 accounts is the most at once.")).toBeVisible();
  await page.goto("/auth/login?add=1&returnTo=/o");
  await page.waitForURL("**/o?notice=accounts_full");
  await expect(page.getByText("5 accounts are signed in already")).toBeVisible();

  // Signing the same person in again replaces their account instead of using a sixth.
  await page.goto("/auth/login?returnTo=/o");
  await page.getByLabel("Email").fill(`five-2-${stamp}@accounts.test`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
  await expect(page.getByText("5 accounts signed in")).toBeVisible();

  // Sign out of one, then there is room again.
  await page.getByRole("button", { name: `Sign out of five-4-${stamp}@accounts.test` }).click();
  await page.waitForURL("**/o");
  await expect(page.getByText("4 accounts signed in")).toBeVisible();
  await expect(page.getByRole("link", { name: "Add another account" })).toBeVisible();
});

test("the switcher works on a phone", async ({ browser }) => {
  const stamp = Date.now();
  const desk = await onboard(browser, `phone-${stamp}@accounts.test`, `Phone Co ${stamp}`, "Phone brand");
  const context = desk.context();
  opened.push(context);
  const home = desk.url();
  const page = await context.newPage();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(home);
  await openAccountMenu(page);
  await page.getByRole("menuitem", { name: "Add another account" }).click();
  await devSignIn(page, `phone-two-${stamp}@accounts.test`);
  await page.waitForURL(home);
  await openAccountMenu(page);
  const menu = page.getByRole("menu");
  await expect(menu.getByRole("menuitem", { name: `Sign out of this account` })).toBeVisible();
  await expect(menu.getByRole("menuitem", { name: "Sign out of all accounts" })).toBeVisible();
  // The menu fits the screen once its opening animation has ended.
  await menu.evaluate(async (el) => {
    await Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished));
  });
  await page.screenshot({ path: "test-results/accounts-phone-menu.png" });
  const box = await menu.boundingBox();
  expect(box && box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box)).toBe(true);
});
