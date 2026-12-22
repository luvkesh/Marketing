/**
 * For the Academy lesson on choosing social channels (10.01): the course's business with its
 * goal and Priya (academy-may-team), and a strategy for the campaign that Priya has written
 * and sent for review. It names the channels, the job of each and what is skipped, so the
 * owner's Strategy page shows a version waiting for their yes. Through the app's own screens.
 */
import { GOAL, PRIYA, day, deadline, fixture as mayTeam } from "./academy-may-team.mjs";

export const TITLE = "May family trips: where we show up";
export const SUMMARY = [
  "Goal: 30 family bookings for May trips, by 15 April.",
  "Instagram and Facebook, to be discovered: short videos and posts for parents in Pune and Mumbai.",
  "Our website, to be compared: one page per trip, with the full price and no hidden costs.",
  "WhatsApp, to talk: every enquiry answered the same day.",
  "Skipping for now: LinkedIn and X. Parents rarely plan a family holiday there, and the owner has two hours a week to review our work.",
].join("\n");
const THEMES = ["Family trips | 60 | Goa, Munnar and Kerala, hill stations", "No hidden costs | 40 | What every price includes"].join("\n");

export async function fixture(ctx) {
  const made = await mayTeam(ctx);
  const base = `/o/${made.org}/b/${made.brand}`;
  const priya = await ctx.as(PRIYA);

  await priya.goto(`${base}/strategy`);
  const form = priya.getByRole("region", { name: "New strategy" });
  await form.getByLabel("From").fill(day());
  await form.getByLabel("To (included)").fill(deadline());
  await form.getByLabel("Title").fill(TITLE);
  await form.getByLabel("Summary").fill(SUMMARY);
  await form.getByLabel("Main themes").fill(THEMES);
  await form.getByLabel(GOAL).check();
  await form.getByRole("button", { name: "Save draft" }).click();
  await priya.getByRole("heading", { name: new RegExp(TITLE) }).waitFor();
  await priya.getByRole("button", { name: "Send for review" }).click();
  await priya.getByText("In review", { exact: true }).first().waitFor();

  await ctx.page.goto(`${base}/home`);
  return made;
}
