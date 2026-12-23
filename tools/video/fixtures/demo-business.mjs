/**
 * The business most videos start from: the demo owner signs in (the dev sign-in of a local
 * or CI stack) and creates "Sunrise Holidays", then skips the guided setup. Everything goes
 * through the app's own screens, as a person would do it (FORMAT.md, "Fixtures").
 */
export const OWNER_EMAIL = "owner@sunriseholidays.example";

export async function fixture(ctx) {
  const { page } = ctx;
  // Straight to sign-in: a local or CI stack sends /auth/login on to the dev sign-in (the
  // landing page's "Sign in" opens a pop-up instead).
  await page.goto("/auth/login");
  await page.getByLabel("Email", { exact: true }).fill(OWNER_EMAIL);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/o");
  // The form saves through its page script: pressed before the script has loaded, the
  // browser sends it as a plain GET and nothing is created.
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Company name").fill("Sunrise Holidays");
  await page.getByLabel("First brand").fill("Sunrise Holidays");
  await page.getByRole("button", { name: /^Create (organization|business)$/ }).click();
  await page.waitForURL("**/setup");
  const match = new URL(page.url()).pathname.match(/^\/o\/([^/]+)\/b\/([^/]+)\//);
  if (!match) throw new Error(`setup opened at an unexpected address: ${page.url()}`);
  const [, org, brand] = match;
  if (!ctx.keepSetup) await page.goto(`/o/${org}/b/${brand}/home`);
  return { org, brand };
}
