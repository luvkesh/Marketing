import { expect, type Browser, type Locator, type Page } from "@playwright/test";

import { NAV, NAV_GROUPS } from "../lib/nav";

export async function onboard(browser: Browser, email: string, org: string, brand: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Continue with email" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
  await page.getByLabel("Company name").fill(org);
  await page.getByLabel("First brand").fill(brand);
  await page.getByRole("button", { name: "Create organization" }).click();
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
