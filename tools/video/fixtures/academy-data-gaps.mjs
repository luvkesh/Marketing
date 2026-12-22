/**
 * For the Academy lesson on missing and old data: "Sunrise Holidays" (demo-business) with two
 * simulated accounts on Connected accounts. The Meta Ads account is connected and synced for
 * the last weeks, so it shows "Fresh"; the Google Analytics account is connected but has never
 * synced, so it shows "Never synced" and the numbers that need it stay unavailable on Results
 * (with their reason, never as zero). Everything is demo data the app badges as such, made
 * through the app's own screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { connect } from "./academy-sample-numbers.mjs";

export const SYNCED = "Sunrise Holidays ads";
export const NEVER_SYNCED = "Sunrise Holidays website";

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${org}/b/${brand}`;
  await connect(page, base, { platform: "Simulated Meta Ads", name: SYNCED, id: "act-sunrise" });
  await connect(page, base, { platform: "Simulated Google Analytics", name: NEVER_SYNCED, id: "ga-sunrise", sync: false });
  await page.goto(`${base}/home`);
  return { org, brand };
}
