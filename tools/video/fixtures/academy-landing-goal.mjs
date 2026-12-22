/**
 * For the Academy lesson on a landing page's one job (12.01): the course's business with its
 * goal and Priya (academy-may-team), its website added on the Website page through a practice
 * website editor (Simulated WordPress), so Page tests can offer its pages, and the two posts
 * of the earlier lessons planned on the calendar. No landing page is planned yet: the film
 * types that entry. Through the app's own screens.
 */
import { GOAL, day, fixture as mayTeam } from "./academy-may-team.mjs";

export const SITE = "Sunrise Holidays website";
export const ACCOUNT = "sunriseholidays";
export const POSTS = ["Munnar with the kids: one clear price", "Goa with the kids: what the price includes"];

/** Connects the practice website editor and adds the brand's site; returns the site's id. */
export async function connectSite(page, base) {
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated WordPress" });
  await page.getByLabel("Display name").fill(SITE);
  await page.getByLabel("Account ID").fill(ACCOUNT);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(`"${SITE}" connected.`).first().waitFor();
  await page.goto(`${base}/website`);
  await page.getByLabel("Name", { exact: true }).fill(SITE);
  await page.getByRole("button", { name: "Add site" }).click();
  await page.waitForURL(/\/website\/[0-9a-f-]+$/);
  return new URL(page.url()).pathname.split("/").pop();
}

/** Plans one calendar entry for the goal, judged by the enquiries worth following up. */
export async function plan(page, base, topic, date, placement) {
  await page.goto(`${base}/calendar`);
  const form = page.getByRole("region", { name: "Plan an entry" });
  await form.getByLabel("Topic").fill(topic);
  await form.getByLabel("Day").fill(date);
  await form.getByLabel("Time").fill("10:00");
  await form.getByLabel("Channel and format").selectOption({ label: placement });
  await form.getByLabel("Goal it serves").selectOption({ label: GOAL });
  await form.getByLabel("Number that shows if it worked").selectOption({ label: "Qualified leads" });
  await form.getByRole("button", { name: "Add to calendar" }).click();
  await form.getByText(`"${topic}" planned.`).waitFor();
}

export async function fixture(ctx) {
  const made = await mayTeam(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;
  const site = await connectSite(page, base);
  await plan(page, base, POSTS[0], day(1), "Instagram post");
  await plan(page, base, POSTS[1], day(3), "Instagram post");
  await page.goto(`${base}/home`);
  return { ...made, site };
}
