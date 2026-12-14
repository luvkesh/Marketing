import { expect, type Browser, type Page } from "@playwright/test";

/** A day `days` from now, as the calendar form takes it. */
export function dayFromNow(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** An objective and one planned calendar entry for it. */
export async function planEntry(page: Page, topic: string, placement: string, day: string): Promise<void> {
  await page.getByRole("link", { name: "Objectives", exact: true }).click();
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("Revenue growth");
  await page.getByRole("button", { name: "Create objective" }).click();
  await expect(page.getByText('Objective "Revenue growth" created.')).toBeVisible();
  await page.getByRole("link", { name: "Calendar", exact: true }).click();
  await page.waitForURL(/\/calendar$/);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(topic);
  await plan.getByLabel("Day").fill(day);
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: placement });
  await plan.getByLabel("Objective it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("KPI that judges it").selectOption({ label: "Return on ad spend (attributed)" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText(`"${topic}" planned.`)).toBeVisible();
}

/** Invites `email` as a marketer and returns their signed-in page on the same brand. */
export async function marketer(browser: Browser, owner: Page, email: string): Promise<Page> {
  const brandHome = owner.url().replace(/\/[^/]+$/, "/home");
  await owner.getByRole("link", { name: "Team", exact: true }).click();
  const form = owner.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Role").selectOption("marketer");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(form.getByText(`Invitation for ${email} created.`)).toBeVisible();
  const link = await form.getByLabel("Invitation link").inputValue();
  const page = await (await browser.newContext()).newPage();
  await page.goto(link);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/invitations/**");
  await page.getByRole("button", { name: "Accept and join" }).click();
  await page.waitForURL("**/home");
  await page.goto(brandHome);
  return page;
}
