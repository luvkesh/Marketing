/**
 * The Academy course's business in the middle of its story (lessons 01.01 to 04.02): Sunrise
 * Holidays (demo-business) with this season's goal on the Goals page, "30 family bookings
 * for May trips" by the next 15 April with a spending limit of INR 60,000, and two posts the
 * AI team wants to publish, waiting for a yes on Home and in Approvals. The goal goes in
 * through the app's own form; the waiting posts are made by the e2e helper, as the AI team
 * would make them (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const GOAL = "30 family bookings for May trips";
export const LIMIT = "Spend at most INR 60,000 on this campaign";

/** Posts the AI team wants to publish, waiting for a yes (tests/e2e_seed_approval.py). */
const WAITING = [
  "Goa with the kids this May: four nights by the beach, one price, no hidden costs. Ask us for the day-by-day plan.",
  "Munnar in May: cool hills, tea gardens and rooms the whole family fits in. One price, no hidden costs.",
];

/** Today in the business's time zone, as YYYY-MM-DD. */
export function today() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

/** The next 15 April at least a week away, as YYYY-MM-DD (the campaign's last day). */
export function deadline() {
  const now = today();
  const year = Number(now.slice(0, 4));
  const soon = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + 7 * 86_400_000));
  return `${year}-04-15` > soon ? `${year}-04-15` : `${year + 1}-04-15`;
}

/** Adds one goal on the Goals page, with an optional limit under "More options". */
export async function addGoal(page, base, { name, kind = "Sales", to = deadline(), priority, limit }) {
  await page.goto(`${base}/objectives`);
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Kind of goal").selectOption({ label: kind });
  await page.getByLabel("To", { exact: true }).fill(to);
  if (priority || limit) {
    await page.getByText("More options", { exact: true }).click();
    if (priority) await page.getByLabel("Priority").selectOption(String(priority));
    if (limit) await page.getByLabel("Describe the limit").fill(limit);
  }
  await page.getByRole("button", { name: "Add goal" }).click();
  await page.getByText(`Goal "${name}" added.`).waitFor();
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await addGoal(page, base, { name: GOAL, priority: 1, limit: LIMIT });
  for (const text of WAITING) ctx.py("tests/e2e_seed_approval.py", made.org, made.brand, text);

  await page.goto(`${base}/home`);
  return made;
}
