import type { Browser, Page } from "@playwright/test";

import { NAV, NAV_GROUPS } from "../lib/nav";

export async function onboard(browser: Browser, email: string, org: string, brand: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in" }).click();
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
  await menu.getByRole("link", { name: label, exact: true }).click();
}
