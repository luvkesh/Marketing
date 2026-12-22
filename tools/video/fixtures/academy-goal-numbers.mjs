/**
 * For the Academy lesson on choosing the numbers that prove a goal: "Sunrise Holidays" with
 * sample numbers (academy-sample-numbers) and the course's goal, "30 family bookings for May
 * trips", with a spending limit and three targets set: the main number and two early signals.
 * The film fills in the fourth (the cost guard) without saving it. Everything goes through
 * the app's own screens (FORMAT.md, "Fixtures").
 */
import { fixture as sampleNumbers } from "./academy-sample-numbers.mjs";

export const GOAL = "30 family bookings for May trips";

/** The next 15 April, as a date field wants it: the course's goal is "by 15 April". */
function nextFifteenthOfApril(today = new Date()) {
  const past = today.getMonth() > 3 || (today.getMonth() === 3 && today.getDate() >= 15);
  return `${today.getFullYear() + (past ? 1 : 0)}-04-15`;
}

/** The currency picker opens a side panel. The form keeps the last choice after a save, so "" puts "Not money" back. */
async function setCurrency(page, code) {
  const field = page.getByLabel("Currency", { exact: true });
  const want = code || "Not money";
  if ((await field.innerText()).includes(want)) return;
  await field.click();
  if (code) await page.getByRole("combobox", { name: "Search currencies" }).fill(code);
  await page.getByRole("option").filter({ hasText: want }).first().click();
  await field.filter({ hasText: want }).waitFor();
}

/** Fills and saves the goal page's "Set a target" form; every field is set, so nothing is left from the last one. */
async function setTarget(page, { number, start = "", target, currency = "", why = "", main = false }) {
  await page.getByLabel("Number to track").selectOption({ label: number });
  await page.getByLabel("Starting point", { exact: true }).fill(start);
  await page.getByLabel("Target", { exact: true }).fill(target);
  await setCurrency(page, currency);
  await page.getByLabel("No starting point? Say why").fill(why);
  await page.getByLabel("The main number for this goal").setChecked(main);
  await page.getByRole("button", { name: "Save target" }).click();
  await page.getByRole("row", { name: new RegExp(`^${number.replace(/ \((higher|lower) is better\)$/, "").replace(/[()]/g, "\\$&")}`) }).waitFor();
}

export async function fixture(ctx) {
  const { org, brand } = await sampleNumbers(ctx);
  const { page } = ctx;
  const base = `/o/${org}/b/${brand}`;

  await page.goto(`${base}/objectives`);
  await page.getByLabel("Name", { exact: true }).fill(GOAL);
  await page.getByLabel("Kind of goal").selectOption({ label: "Sales" });
  await page.locator("#timeframe_end").fill(nextFifteenthOfApril());
  await page.getByText("More options").click();
  await page.getByLabel("Priority").selectOption("1");
  await page.getByLabel("A limit to respect").selectOption("budget");
  await page.getByLabel("Describe the limit").fill("Spend at most ₹60,000 on the whole campaign");
  await page.getByRole("button", { name: "Add goal" }).click();
  await page.getByText(`Goal "${GOAL}" added.`).waitFor();

  await page.getByRole("link", { name: GOAL }).click();
  await page.waitForURL(/\/objectives\/[0-9a-f-]+$/);
  await setTarget(page, { number: "Revenue (first-party) (higher is better)", target: "1350000", currency: "INR", why: "A new campaign: no May bookings yet", main: true });
  await setTarget(page, { number: "Qualified leads (higher is better)", target: "120", why: "The enquiry form is not connected yet" });
  await setTarget(page, { number: "Conversion rate (higher is better)", target: "2", why: "The website's numbers are not connected yet" });

  await page.goto(`${base}/home`);
  return { org, brand };
}
