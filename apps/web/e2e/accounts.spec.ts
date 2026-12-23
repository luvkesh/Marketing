import { expect, test, type BrowserContext, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";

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
  // The added account opens, like Google's switcher: it has no business yet, so the list.
  await alpha.waitForURL("**/o?notice=account_added");
  await expect(alpha.getByText("Account added")).toBeVisible();

  // The list shows both accounts; the second creates its own business.
  await expect(alpha.getByText("2 accounts signed in")).toBeVisible();
  await expect(alpha.getByRole("group", { name: first })).toBeVisible();
  await expect(alpha.getByRole("group", { name: second }).getByText("No businesses yet.")).toBeVisible();
  await alpha.getByLabel("Owned by").selectOption({ label: second });
  await alpha.getByLabel("Company name").fill(`Beta ${stamp}`);
  await alpha.getByLabel("First brand").fill("Beta brand");
  // Tests expect rupees and India time; the form guesses from the browser otherwise.
  await alpha.getByLabel("Where is your business?").selectOption("IN");
  await alpha.getByRole("button", { name: "Create business" }).click();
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
    await page.waitForURL((url) => url.pathname === "/o");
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
  await page.waitForURL("**/o?notice=account_added");
  await page.goto(home);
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

test("adding an account that is already signed in says so", async ({ browser }) => {
  const stamp = Date.now();
  const email = `again-${stamp}@accounts.test`;
  const page = await onboard(browser, email, `Again Co ${stamp}`, "Again brand");
  opened.push(page.context());
  await openAccountMenu(page);
  await page.getByRole("menuitem", { name: "Add another account" }).click();
  await devSignIn(page, email);
  await page.waitForURL("**/o?notice=same_account");
  await expect(page.getByText("That account is already signed in here")).toBeVisible();
  await expect(page.getByText(`Signed in as ${email}`)).toBeVisible();

  // Adding a business is its own item in the menu, not a sign-in.
  await page.getByRole("link", { name: new RegExp(`Again Co ${stamp}`) }).click();
  await openAccountMenu(page);
  await page.getByRole("menuitem", { name: "Add another business" }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await expect(page.getByRole("heading", { name: "Add another business" })).toBeVisible();
});

test("an added account with a business opens it", async ({ browser }) => {
  const stamp = Date.now();
  const second = `owner-two-${stamp}@accounts.test`;
  const other = await onboard(browser, second, `Second Co ${stamp}`, "Second brand");
  opened.push(other.context());
  const secondOrg = new URL(other.url()).pathname.split("/")[2];
  const page = await onboard(browser, `owner-one-${stamp}@accounts.test`, `First Co ${stamp}`, "First brand");
  opened.push(page.context());
  await openAccountMenu(page);
  await page.getByRole("menuitem", { name: "Add another account" }).click();
  await devSignIn(page, second);
  await page.waitForURL((url) => url.pathname.startsWith(`/o/${secondOrg}/`));
  await openAccountMenu(page);
  await expect(page.getByRole("menu").getByText(second, { exact: true }).first()).toBeVisible();
});

test("a business two accounts share opens as the account chosen, and an invitation survives adding its account", async ({
  browser,
}) => {
  const stamp = Date.now();
  const ownerEmail = `shared-owner-${stamp}@accounts.test`;
  const viewerEmail = `shared-viewer-${stamp}@accounts.test`;
  const owner = await onboard(browser, ownerEmail, `Shared Co ${stamp}`, "Shared brand");
  opened.push(owner.context());
  const org = new URL(owner.url()).pathname.split("/")[2];

  // The viewer, signed in here with their own business, opens an invitation meant for them
  // only after adding that account (t3-05): first signed in as someone else.
  const other = `shared-other-${stamp}@accounts.test`;
  const page = await onboard(browser, other, `Other Co ${stamp}`, "Other brand");
  opened.push(page.context());
  await openPage(owner, "Team");
  await owner.waitForURL(/\/team$/);
  const invite = owner.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(viewerEmail);
  await invite.getByLabel("Role").selectOption("viewer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await expect(invite.getByText(`Invitation for ${viewerEmail} created.`)).toBeVisible();
  const link = await invite.getByLabel("Invitation link").inputValue();
  await page.goto(link);
  await page.getByRole("link", { name: `Add ${viewerEmail}` }).click();
  await devSignIn(page, viewerEmail);
  // Back on the invitation, as the added account.
  await page.waitForURL("**/invitations/**");
  await page.getByRole("button", { name: "Accept and join" }).click();
  await page.waitForURL(`**/o/${org}/**/home`);

  // The owner is added too: the business is listed once under each account (t4-01).
  await openAccountMenu(page);
  await page.getByRole("menuitem", { name: "Add another account" }).click();
  await devSignIn(page, ownerEmail);
  // The added account opens its business as itself, though the viewer is a member too.
  await page.waitForURL(`**/o/${org}/**`);
  await openAccountMenu(page);
  await expect(page.getByRole("menu").getByText(ownerEmail, { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("menu").getByText("Role: Super Admin")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/o");
  await expect(page.getByRole("group", { name: ownerEmail }).getByRole("link", { name: new RegExp(`Shared Co ${stamp}`) })).toBeVisible();
  await page.getByRole("group", { name: viewerEmail }).getByRole("link", { name: new RegExp(`Shared Co ${stamp}`) }).click();
  await page.waitForURL(`**/o/${org}/**/home`);
  await openAccountMenu(page);
  await expect(page.getByRole("menu").getByText("Role: Viewer")).toBeVisible();
  // The switcher offers the same business as the owner.
  await page.getByRole("menuitem", { name: new RegExp(`Shared Co ${stamp}.*${ownerEmail}`) }).click();
  await page.waitForURL(`**/o/${org}/**/home`);
  await openAccountMenu(page);
  await expect(page.getByRole("menu").getByText("Role: Super Admin")).toBeVisible();
});
