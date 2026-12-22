/**
 * For the Academy lessons on reading results: "Sunrise Holidays" (demo-business) with one
 * simulated Meta Ads account, connected and synced for the last weeks, so Results has sample
 * numbers to compare (a week against the week before) and Connected accounts has a card with
 * a freshness badge. Everything is demo data the app badges as such, made through the app's
 * own screens (FORMAT.md, "Fixtures").
 */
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

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${org}/b/${brand}`;
  await connect(page, base, { platform: "Simulated Meta Ads", name: "Sunrise Holidays ads", id: "act-sunrise" });
  await page.goto(`${base}/home`);
  return { org, brand };
}
