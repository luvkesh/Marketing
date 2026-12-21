/**
 * For the team and rights explainer: Sunrise Holidays with a second brand, Sunrise Weddings,
 * and one teammate who has joined as a marketer through an invitation link, so the video can
 * change a real person's rights. Everything goes through the app's own screens.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const TEAMMATE_EMAIL = "riya@sunriseholidays.example";

export async function fixture(ctx) {
  const { page, browser } = ctx;
  const { org, brand } = await demoBusiness(ctx);

  // A second brand, so "Only these brands" has something to choose between.
  await page.goto(`/o/${org}/brands/new`);
  await page.getByLabel("Brand name").fill("Sunrise Weddings");
  await page.getByRole("button", { name: /Add|Create/ }).first().click();
  await page.waitForURL(/\/b\/[^/]+\//);
  await page.goto(`/o/${org}/b/${brand}/team`);

  // Invite the teammate as a marketer on all brands, and copy the link the app gives.
  const form = page.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email", { exact: true }).fill(TEAMMATE_EMAIL);
  await form.getByRole("button", { name: "Create invitation" }).click();
  await form.getByText(`Invitation for ${TEAMMATE_EMAIL} created.`).waitFor();
  const link = await form.getByLabel("Invitation link").inputValue();

  // The teammate opens the link in their own browser, signs in and accepts.
  const other = await (await browser.newContext({ baseURL: new URL(page.url()).origin })).newPage();
  await other.goto(link);
  await other.getByLabel("Email", { exact: true }).fill(TEAMMATE_EMAIL);
  await other.getByRole("button", { name: "Sign in" }).click();
  await other.waitForURL("**/invitations/**");
  await other.getByRole("button", { name: "Accept and join" }).click();
  await other.waitForURL("**/home");
  await other.context().close();

  await page.goto(`/o/${org}/b/${brand}/home`);
  return { org, brand };
}
