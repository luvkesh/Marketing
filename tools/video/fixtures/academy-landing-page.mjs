/**
 * For the Academy lesson on drafting a landing page (12.02): the course's business with its
 * goal and Priya (academy-may-team), its website on a practice website editor (Simulated
 * WordPress), and one landing page on its way through the Studio: planned on the calendar,
 * Priya's brief and main version approved by the owner, and the "Website landing page"
 * version written, checked and approved. It is not drafted as a page of the site yet: the
 * film's own setup steps do that. The same page is planned a second time with no brief, so
 * the Studio's "Or make a post already on your calendar" offers it on camera. Priya writes and the owner approves (nobody approves their own
 * work). Through the app's own screens.
 */
import { PRIYA, day, fixture as mayTeam } from "./academy-may-team.mjs";
import { connectSite, plan } from "./academy-landing-goal.mjs";

export const TOPIC = "Landing page: Munnar with the kids (written by hand)";
export const NEXT_TOPIC = "Landing page: Munnar with the kids";
export const PLACEMENT = "Website landing page";

export const TITLE = "Munnar with the kids: one clear price";
export const DESCRIPTION = "A Munnar family holiday for May, planned for parents. One price covers stay, transport and sightseeing. No hidden costs.";
export const MESSAGE = "Munnar this May, planned for families. One price covers stay, transport and sightseeing. No hidden costs.";
export const KEY_MESSAGES = ["Munnar with the kids, one clear price (the promise the post made)", "One price covers stay, transport and sightseeing", "No hidden costs"].join("\n");
export const NEXT_STEP = "Message us on WhatsApp";
export const TEXT = [
  "Planning the summer school holidays? Here is a Munnar trip planned for families. The price you see is the price you pay. No hidden costs.",
  "What the price covers:",
  "- Your stay\n- Transport\n- Sightseeing",
  "Your next step: message us on WhatsApp and we will send you the day-by-day plan.",
].join("\n\n");

export async function fixture(ctx) {
  const made = await mayTeam(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;
  const priya = await ctx.as(PRIYA);

  const site = await connectSite(page, base);
  await plan(page, base, TOPIC, day(5), PLACEMENT);

  // The brief: Priya writes it from the calendar entry, the owner approves it.
  await priya.goto(`${base}/studio`);
  await priya.getByRole("button", { name: "Write a brief yourself" }).click();
  const entries = priya.getByLabel("Calendar entry");
  const wanted = (await entries.locator("option").allTextContents()).find((t) => t.includes(TOPIC));
  await entries.selectOption({ label: wanted });
  await priya.getByLabel("Key messages (optional)").fill(KEY_MESSAGES);
  await priya.locator("#cta").fill(NEXT_STEP);
  await priya.getByRole("button", { name: "Start brief" }).click();
  await priya.waitForURL(/\/studio\/briefs\//);
  await priya.getByRole("button", { name: "Send for review" }).click();
  await priya.getByRole("button", { name: "Back to draft" }).waitFor();
  await page.goto(priya.url());
  await page.getByRole("button", { name: "Approve brief" }).click();
  await page.getByText("Approved. The main version can be written now.").waitFor();

  // The main version: the message and its facts, once.
  await priya.reload();
  await priya.getByRole("link", { name: "Write it yourself" }).click();
  await priya.getByLabel("The idea").fill("One page for parents who tapped the Munnar post: the price promise again, then one next step.");
  await priya.getByLabel("Headline").fill(TITLE);
  await priya.getByLabel("Main message").fill(MESSAGE);
  await priya.getByLabel("Text", { exact: true }).fill(`${MESSAGE} ${NEXT_STEP} for the day-by-day plan.`);
  await priya.getByRole("button", { name: "Save version" }).click();
  await priya.waitForURL(/\/studio\/content\//);
  await priya.getByRole("button", { name: "Send for checks" }).click();
  await priya.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();
  const main = priya.url();
  await page.goto(main);
  await page.getByRole("button", { name: "Approve content" }).click();
  await page.getByText("Approved. Channel versions can be made now.").waitFor();

  // The landing page version: title, description and text, checked and approved.
  await priya.reload();
  await priya.getByRole("link", { name: "Make a channel version" }).click();
  await priya.getByLabel("Channel and format").selectOption({ label: PLACEMENT });
  await priya.getByRole("button", { name: "Continue" }).click();
  const copy = priya.getByLabel("Text", { exact: true });
  // Typing before the editor has loaded can leave the old text in the field.
  for (let i = 0; i < 15; i++) {
    await copy.fill(TEXT);
    if ((await copy.inputValue()) === TEXT) break;
    await priya.waitForTimeout(1000);
  }
  await priya.getByLabel("Title", { exact: true }).fill(TITLE);
  await priya.getByLabel("Description", { exact: true }).fill(DESCRIPTION);
  await priya.getByRole("button", { name: "Save channel version" }).click();
  await priya.waitForURL(/\/studio\/adaptations\//);
  await priya.getByRole("button", { name: "Send for checks" }).click();
  await priya.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  const landing = priya.url();
  await page.goto(landing);
  await page.getByRole("button", { name: "Approve channel version" }).click();
  await page.getByText("Approved for this channel.").waitFor();

  // The same page, planned again with no brief yet, so the Studio offers it under "Which post".
  await plan(page, base, NEXT_TOPIC, day(8), PLACEMENT);

  await page.goto(`${base}/home`);
  return { ...made, site, main: main.split("/").pop(), landing: landing.split("/").pop() };
}
