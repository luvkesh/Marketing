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
  const brand = /^\/o\/[^/]+\/b\/[^/]+/.exec(new URL(owner.url()).pathname);
  if (!brand) throw new Error(`not on a brand page: ${owner.url()}`);
  const brandHome = new URL(`${brand[0]}/home`, owner.url()).toString();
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

/**
 * The short path to an approved adaptation: the writer starts the brief and the master
 * content and adapts it; the owner approves each step. Leaves both pages on the adaptation.
 */
/** ``media``: the titles of stored, licensed image assets the adaptation shows. */
export async function approvedAdaptation(owner: Page, writer: Page, text: string, media: string[] = []): Promise<string> {
  await writer.getByRole("link", { name: "Studio", exact: true }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Hill stations are a short flight away");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await expect(writer.getByRole("button", { name: "Approve brief" })).toBeVisible();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await expect(owner.getByText("Approved. Master content can be written for it.")).toBeVisible();

  await writer.reload();
  await writer.getByRole("link", { name: "Write master content" }).click();
  await writer.getByLabel("Concept").fill("Cool hill towns for the monsoon.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Core message").fill("The hills are a short flight away.");
  await writer.getByLabel("Body").fill("Hill stations are a short flight away, and cool all monsoon.");
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(writer.getByTestId("qa-panel").getByTestId("qa-check").first()).toBeVisible();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve content" }).click();
  await expect(owner.getByText("Approved. It can now be adapted for channels.")).toBeVisible();

  await writer.reload();
  await writer.getByRole("link", { name: "Adapt for a channel" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  await writer.getByLabel("Text", { exact: true }).fill(text);
  for (const title of media) await writer.getByLabel(`Use ${title}`).check();
  await writer.getByRole("button", { name: "Save adaptation" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send to QA" }).click();
  await expect(writer.getByTestId("qa-panel").getByText("Within the format's limits")).toBeVisible();
  const url = writer.url();
  await owner.goto(url);
  await owner.getByRole("button", { name: "Approve adaptation" }).click();
  await expect(owner.getByText("Approved for this channel.")).toBeVisible();
  return url;
}
