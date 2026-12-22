/**
 * The Academy course's business with three goals competing for attention (lesson 03.01):
 * everything in academy-may-campaign (the season's goal "30 family bookings for May trips"
 * with its spending limit, and two posts waiting for a yes), plus two smaller goals that have
 * no limit yet, so the Goals page shows its "Needs limits" labels and three sliders under
 * "How much each goal matters". All three goals go in through the app's own form.
 */
import { addGoal, fixture as mayCampaign } from "./academy-may-campaign.mjs";

export const REVIEWS = "More Google reviews from happy families";
export const NEWSLETTER = "More newsletter readers for next season";

export async function fixture(ctx) {
  const made = await mayCampaign(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await addGoal(page, base, { name: REVIEWS, kind: "Keep customers coming back" });
  await addGoal(page, base, { name: NEWSLETTER, kind: "Brand awareness" });

  await page.goto(`${base}/home`);
  return made;
}
