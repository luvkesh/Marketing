/**
 * For the Academy lesson on opening a market: "Sunrise Holidays" (demo-business) writing in
 * English and Hindi, with its home market already on Languages and markets (Pune and Mumbai,
 * in rupees) and two approved statements, written by the marketer (Priya) and approved by
 * the owner: the "no hidden costs" promise and the Kerala price in rupees. The film fills in
 * the next market (Dubai) and its scene setup saves it. Everything goes through the app's
 * own screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { marketer } from "./lib/studio.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const PROMISE = ["No hidden costs: the price we quote is the price you pay.", "document: Sunrise Holidays price promise — signed by the owner"];
export const KERALA_PRICE = ["Kerala family holiday, 5 days: from ₹40,000 for a family of four.", "document: Sunrise Holidays price list — Kerala, May trips"];

/** The writer adds a statement on Approved statements and the owner approves it. */
export async function statement(owner, writer, base, [text, evidence]) {
  await writer.goto(`${base}/claims`);
  await writer.getByLabel("Statement", { exact: true }).last().fill(text);
  await writer.getByLabel("Evidence", { exact: true }).last().fill(evidence);
  await writer.getByRole("button", { name: "Save draft" }).click();
  await writer.getByText("Statement saved as a draft.").waitFor();
  // The page's "Sent for approval." and "Approved." notes go when the list redraws, so
  // wait for the button to go instead.
  const send = writer.getByRole("button", { name: "Send for approval" });
  await send.first().click();
  await send.waitFor({ state: "detached" });
  const approve = owner.getByRole("button", { name: "Approve", exact: true });
  for (let i = 0; i < 6; i++) {
    await owner.goto(`${base}/claims`);
    if (await approve.count()) break;
    await owner.waitForTimeout(2000);
  }
  await approve.first().click();
  await approve.waitFor({ state: "detached" });
}

/** Ticks the brand's languages and saves the words that are never translated. */
export async function languages(page, base, { also = ["Hindi (हिन्दी)"], glossary = "" } = {}) {
  await page.goto(`${base}/languages`);
  const mine = page.getByRole("group", { name: "Languages you write in" });
  for (const name of also) await mine.getByLabel(name).check();
  await page.getByLabel("Words never translated").fill(glossary);
  await page.getByRole("button", { name: "Save languages" }).click();
  await page.getByText("Languages saved.").waitFor();
}

/** Adds a market on Languages and markets: cities are in Maharashtra unless `state` says otherwise. */
export async function market(page, base, { country = "India", name, cities = [], state = "Maharashtra", speaks = ["English", "Hindi (हिन्दी)"] }) {
  await page.goto(`${base}/languages`);
  // The page also holds a (folded) form for each market it already has: fill the new one's.
  const form = page.locator("form").filter({ has: page.getByRole("button", { name: "Add market" }) });
  await form.getByLabel("Country").selectOption({ label: country });
  await form.getByLabel("Name (optional)").fill(name);
  if (cities.length) {
    await form.getByLabel("Kind of place").selectOption({ label: "A city in India" });
    await form.getByLabel("State", { exact: true }).selectOption({ label: state });
    for (const city of cities) {
      await form.getByLabel("City", { exact: true }).fill(city);
      await form.getByRole("button", { name: "Add place" }).click();
    }
  }
  const its = form.getByRole("group", { name: "Languages its posts are written in" });
  for (const language of speaks) await its.getByLabel(language).check();
  await form.getByRole("button", { name: "Add market" }).click();
  await page.getByText("Market added.").waitFor();
}

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page, browser } = ctx;
  const base = `/o/${org}/b/${brand}`;
  await languages(page, base);
  await market(page, base, { name: "Pune and Mumbai", cities: ["Pune", "Mumbai"] });
  const writer = await marketer(browser, page, WRITER_EMAIL);
  await statement(page, writer, base, PROMISE);
  await statement(page, writer, base, KERALA_PRICE);
  await writer.context().close();
  await page.goto(`${base}/home`);
  return { org, brand };
}
