/**
 * For the Academy lessons on creators (17.01 and 17.02): Sunrise Holidays (demo-business)
 * with India listed under "Languages and markets" and six test creators on the Creators
 * page, each added through "Add a creator you know" with "Use test data" ticked, for the
 * topics the lessons use. The app's simulated creator directory makes each one's counts
 * from its handle, always the same, and badges every one "Demo data":
 *
 *   little_footprints_vlogs   YouTube    342,614 followers  Fit 100 (only 80 of 100 points checked)
 *   slow_miles_with_kids      Instagram   31,622 followers  Fit 100, followers mostly in India
 *   kerala_travels_with_kids  Instagram   68,115 followers  Fit 75
 *   global_kids_diaries       Instagram   34,226 followers  Fit 65, followers mostly in the UK
 *   pune_mums                 Instagram  434,362 followers  Fit 45, low engagement
 *   jetset_explorer_official  Instagram  454,043 followers  Fit 0, followers mostly in the US
 *
 * Nothing is sent and nobody real is named: the handles are made up (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

/** What Sunrise Holidays would work with a creator on: the topics the fit is scored against. */
export const TOPICS = "family trips, beaches";

/** Platform and handle, in the order they are added. */
export const CREATORS = [
  ["instagram", "jetset_explorer_official"],
  ["instagram", "pune_mums"],
  ["instagram", "global_kids_diaries"],
  ["instagram", "kerala_travels_with_kids"],
  ["instagram", "slow_miles_with_kids"],
  ["youtube", "little_footprints_vlogs"],
];

/** Lists India as a place the brand sells in, so a creator's audience country can be scored. */
export async function addIndia(page, base) {
  await page.goto(`${base}/languages`);
  await page.getByRole("button", { name: "Add market" }).click();
  await page.getByTestId("markets").waitFor();
}

/** Adds one test creator by handle on the Creators page (already open). */
export async function addCreator(page, platform, handle) {
  await page.getByLabel("Handle").fill(`@${handle}`);
  await page.getByLabel("What you would work with them on (optional)").fill(TOPICS);
  await page.locator("#cr-add-platform").selectOption(platform);
  await page.locator("#cr-add-demo").check();
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await page.getByTestId("creator").filter({ hasText: `@${handle} on` }).waitFor();
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await addIndia(page, base);
  await page.goto(`${base}/creators`);
  await page.getByText("Add a creator you know", { exact: true }).click();
  for (const [platform, handle] of CREATORS) await addCreator(page, platform, handle);

  await page.goto(`${base}/home`);
  return made;
}
