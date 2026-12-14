import type { Browser, Page } from "@playwright/test";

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
  await page.waitForURL("**/home");
  return page;
}
