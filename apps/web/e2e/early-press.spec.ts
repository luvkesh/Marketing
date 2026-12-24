import { expect, test, type Locator, type Page } from "@playwright/test";

import { freshPage, hydrated, onboard, openPage } from "./helpers";

/**
 * A press before the page is ready (a slow phone, or "Approve" pressed straight from a link).
 * Until its scripts have arrived a page is only what the server sent, and the browser sends a
 * form by itself. The app's forms name their action for that case (components/action-form.tsx),
 * so the press still does its work; without it the form went out as a plain GET, the page
 * reloaded with the fields in its address and nothing was saved.
 */

/** Keeps the page's scripts from arriving until the returned function is called. */
async function holdScripts(page: Page): Promise<() => void> {
  let release!: () => void;
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/_next\/static\/.*\.js(\?.*)?$/, async (route) => {
    await held;
    await route.continue().catch(() => undefined);
  });
  return release;
}

/** Whether React has hydrated the element yet (see `hydrated` in helpers). */
const ready = (element: Locator) => element.evaluate((el) => Object.keys(el).some((k) => k.startsWith("__reactProps$")));

test("early press: a form pressed before the page is ready saves, and a refused one says why", async ({ browser }) => {
  const page = await onboard(browser, `early-${Date.now()}@example.test`, "Early Co", "Main");
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  const goals = page.url();
  const name = page.getByLabel("Name", { exact: true });
  const add = page.getByRole("button", { name: "Add goal" });
  const clash = page.getByText("That clashes with something already saved");

  const release = await holdScripts(page);
  await page.goto(goals, { waitUntil: "domcontentloaded" });
  expect(await ready(add)).toBe(false);
  await name.fill("Revenue growth");
  await add.click();
  await expect(page.getByText('Goal "Revenue growth" added.')).toBeVisible();
  // The browser posted the form itself: nothing went into the address, and the page that came
  // back is still without its scripts.
  expect(page.url()).toBe(goals);
  expect(await ready(add)).toBe(false);

  // Refused by the server, because the name is taken: the reason shows the same way.
  await name.fill("Revenue growth");
  await add.click();
  await expect(clash).toBeVisible();
  expect(page.url()).toBe(goals);

  // The weights form submits the same way.
  await page.getByRole("button", { name: "Save weights" }).click();
  await expect(page.getByText(/Saved as version \d+\./)).toBeVisible();
  expect(page.url()).toBe(goals);

  // Once the page is ready the form works as it always has: its own script sends it, and a
  // refused save keeps what was typed.
  release();
  await page.goto(goals);
  await hydrated(add);
  await expect(clash).toBeHidden();
  await name.fill("Revenue growth");
  await add.click();
  await expect(clash).toBeVisible();
  await expect(name).toHaveValue("Revenue growth");
  await name.fill("More bookings");
  await add.click();
  await expect(page.getByText('Goal "More bookings" added.')).toBeVisible();
});

test("early press: a new company is created by a press before the page is ready", async ({ browser }) => {
  const page = await freshPage(browser);
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Continue with email" }).click();
  await page.getByLabel("Email").fill(`early-new-${Date.now()}@example.test`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");

  await holdScripts(page);
  await page.goto(page.url(), { waitUntil: "domcontentloaded" });
  const create = page.getByRole("button", { name: "Create business" });
  expect(await ready(create)).toBe(false);
  await page.getByLabel("Company name").fill("Early Start Co");
  await page.getByLabel("First brand").fill("Main");
  await create.click();
  // The guided setup of the new company opens, as it does for a press on a ready page. (Its
  // scripts are held too, so the page never reaches its load event.)
  await page.waitForURL("**/setup", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("Early Start Co").first()).toBeVisible();
});

test("early press: Add competitor in setup saves on the first press", async ({ browser }) => {
  const page = await onboard(browser, `early-rival-${Date.now()}@example.test`, "Early Rival Co", "Main");
  const competitors = page.url().replace(/\/home$/, "/setup?step=competitors");
  const add = page.getByRole("button", { name: "Add competitor" });

  await holdScripts(page);
  await page.goto(competitors, { waitUntil: "domcontentloaded" });
  expect(await ready(add)).toBe(false);
  await page.getByLabel("Name", { exact: true }).fill("Rival Early");
  await page.getByLabel("Website (optional)").fill("rival-early.example");
  await add.click();
  await expect(page.getByText("Rival Early added. Add another, or continue.")).toBeVisible();
  expect(page.url()).toBe(new URL(competitors, page.url()).href);
  await expect(page.getByRole("list", { name: "Your competitors" }).getByText("Rival Early")).toBeVisible();
});
