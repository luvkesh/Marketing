import { expect, test, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";

import { NAV, NAV_GROUPS } from "../lib/nav";

/** Contexts opened by freshPage, with the spec file that opened them. */
const opened: { file: string; context: BrowserContext }[] = [];

/**
 * A page in a new browser context (a new person or device). One browser serves a worker's
 * whole run, so contexts nobody closes pile up: a CI run opens a few hundred, each with its
 * last page still loaded, and late specs ran out of memory and time. Files run one at a
 * time in a worker, so contexts from earlier files are closed here, before a new one opens.
 */
export async function freshPage(browser: Browser, options?: Parameters<Browser["newContext"]>[0]): Promise<Page> {
  const file = test.info().file;
  for (let i = opened.length - 1; i >= 0; i--) {
    const entry = opened[i]!;
    if (entry.file === file) continue;
    opened.splice(i, 1);
    await entry.context.close().catch(() => undefined);
  }
  const context = await browser.newContext(options);
  opened.push({ file, context });
  return context.newPage();
}

export async function onboard(browser: Browser, email: string, org: string, brand: string): Promise<Page> {
  const page = await freshPage(browser);
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Continue with email" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.pathname === "/o");
  await page.getByLabel("Company name").fill(org);
  await page.getByLabel("First brand").fill(brand);
  // Tests expect rupees and India time; the form guesses from the browser otherwise.
  await page.getByLabel("Where is your business?").selectOption("IN");
  await page.getByRole("button", { name: "Create business" }).click();
  // A new organization opens the guided setup; these tests go straight on to Home.
  await page.waitForURL("**/setup");
  await page.goto(page.url().replace(/\/setup$/, "/home"));
  return page;
}

/**
 * Opens a brand page from the sidebar by its menu label, opening its group first when
 * the group is closed (the menu groups pages and shows the current page's group).
 */
export async function openPage(page: Page, label: string): Promise<void> {
  const item = NAV.find((i) => i.label === label);
  if (!item) throw new Error(`No page called “${label}” in the menu`);
  const menu = page.getByRole("navigation", { name: "Modules" });
  if (item.group) {
    const group = NAV_GROUPS.find((g) => g.id === item.group);
    if (!group) throw new Error(`No menu group “${item.group}”`);
    const toggle = menu.getByRole("button", { name: group.label, exact: true });
    if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
  }
  const link = menu.getByRole("link", { name: label, exact: true });
  await expect(link).toBeVisible();
  // A group opens with a short height animation. Until it ends, the page's link is partly
  // clipped while the groups below it still move, so a click then can land on a neighbour
  // (CI once ended on Results after asking for Budgets). Wait for the menu to settle first.
  // An animation that is cancelled (a re-render can restart it) rejects `finished` with an
  // AbortError, so wait again until none is left running instead of failing on it.
  await link.evaluate(async (el) => {
    const group = el.closest("[data-state]");
    for (let round = 0; round < 10; round++) {
      const running = (group?.getAnimations({ subtree: true }) ?? []).filter((a) => a.playState === "running");
      if (running.length === 0) return;
      await Promise.all(running.map((a) => a.finished.catch(() => undefined)));
    }
  });
  await link.click();
  await page.waitForURL((url) => url.pathname.endsWith(`/${item.segment}`));
}

/**
 * Waits until React has hydrated an element of a page that was loaded in full (goto, reload
 * or a plain GET form). Typing into a controlled field before then is undone by hydration,
 * and fill() then adds to the old text instead of replacing it. React marks a hydrated
 * element with its props under a `__reactProps$` key.
 */
export async function hydrated(locator: Locator): Promise<void> {
  await expect
    .poll(() => locator.evaluate((el) => Object.keys(el).some((k) => k.startsWith("__reactProps$"))))
    .toBe(true);
}
