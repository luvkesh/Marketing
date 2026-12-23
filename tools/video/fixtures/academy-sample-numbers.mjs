/**
 * For the Academy lessons on reading results: "Sunrise Holidays" (demo-business) with one
 * simulated Meta Ads account, connected and synced for the last weeks, so Results has sample
 * numbers to compare (a week against the week before, with a click rate that fell) and
 * Connected accounts has a card with a freshness badge. Everything is demo data the app badges
 * as such, made through the app's own screens (FORMAT.md, "Fixtures").
 */
import { createHash } from "node:crypto";
import { fixture as demoBusiness } from "./demo-business.mjs";

/** "2026-12-20" in the business's time zone, `offset` days from today. */
export function day(offset = 0) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));
}

/** Connects a simulated account by its ID on Connected accounts; syncs it when `sync` is set. */
export async function connect(page, base, { platform, name, id, sync = true }) {
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: platform });
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Account ID").fill(id);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(new RegExp(`"${name}" connected\\.`)).waitFor();
  if (!sync) return;
  const account = page.getByRole("region", { name: `${name} account` });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(-45));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await account.getByText(/^Synced/).waitFor();
}

/**
 * The simulated account's click rate on a day, per 10,000 times shown. The simulated platform
 * (mos/connectors/simulated/ads.py, `_impressions`) draws it from the account ID and the day,
 * so the same account goes up in one week and down in the next.
 */
function clickRate(id, date) {
  const hash = (text) => createHash("sha256").update(text).digest();
  const campaign = 120_200_000_000_000_000n + BigInt(hash(`${id}|campaign`).readUInt32BE(0)) * 1000n + 1n;
  return 80 + (170 * Number(hash(`${campaign}|${date}|ctr`).readBigUInt64BE(0) % 10_000n)) / 10_000;
}

/** An account ID whose click rate over the last seven full days is well below the seven before, whatever today is. */
export function fallingAccount() {
  const week = (id, newest) => [0, 1, 2, 3, 4, 5, 6].reduce((sum, n) => sum + clickRate(id, day(newest - n)), 0);
  for (let n = 1; n <= 2000; n++) {
    const id = n === 1 ? "act-sunrise" : `act-sunrise-${n}`;
    const change = week(id, -1) / week(id, -8) - 1;
    if (change < -0.25 && change > -0.4) return id;
  }
  throw new Error("No simulated account has a click rate that fell this week: has mos/connectors/simulated/ads.py changed?");
}

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${org}/b/${brand}`;
  await connect(page, base, { platform: "Simulated Meta Ads", name: "Sunrise Holidays ads", id: fallingAccount() });
  // "What changed this week" opens Fix a drop on the click rate, so the app must agree that it fell.
  await page.goto(`${base}/analytics/drops/ctr?days=7&sample=1`);
  await page.getByTestId("drop-hero").getByText(/Down \d/).waitFor();
  await page.goto(`${base}/home`);
  return { org, brand };
}
