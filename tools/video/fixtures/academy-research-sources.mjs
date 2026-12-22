/**
 * The Academy course's business with its first customer research in place (lessons 04.01
 * and 04.02): Sunrise Holidays (demo-business) with two sources on the Research page and
 * two findings a person recorded from them, so the page shows findings with their grades and
 * the sources behind them, and "Ask the AI researcher" has something to read. Everything
 * goes in through the Research page's own forms; no AI runs here.
 *
 * The second source is a real published study, with the sentence it is cited for (read on
 * 22 Dec 2026). The first stands for the agency's own notes of what parents asked.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const NOTES = "Enquiry notes: what parents asked us last season";
export const STUDY = "2021 Trust in Advertising study";

const SOURCES = [
  {
    title: NOTES,
    publisher: "Sunrise Holidays, our own notes",
    quote: "Is the hotel pool safe for a four-year-old? Can my mother manage the walk from the bus? Is everything included? Last time there were extra charges.",
  },
  {
    title: STUDY,
    publisher: "Nielsen",
    link: "https://www.nielsen.com/insights/2021/beyond-martech-building-trust-with-consumers-and-engaging-where-sentiment-is-high/",
    quote: "88% of global respondents trust recommendations from people they know more than any other channel.",
  },
];

const FINDINGS = [
  {
    topic: "Whom buyers trust",
    finding: "People trust recommendations from people they know more than any other channel: 88% in Nielsen's 2021 survey.",
    matters: "70",
    source: STUDY,
    quote: "88% of global respondents",
  },
  {
    topic: "Why families hesitate",
    finding: "Parents ask about pool safety and extra charges before they ask about the price.",
    matters: "90",
    source: NOTES,
    quote: "Is the hotel pool safe for a four-year-old?",
  },
];

/** Adds one reference with the Research page's "Add a reference" form. */
export async function addReference(page, base, { title, publisher, link, quote }) {
  await page.goto(`${base}/research`);
  await page.getByLabel("Title", { exact: true }).fill(title);
  await page.getByLabel("Publisher").fill(publisher);
  if (link) await page.getByLabel("Link", { exact: true }).fill(link);
  if (quote) await page.getByLabel("Quote (optional)").fill(quote);
  await page.getByRole("button", { name: "Add reference" }).click();
  await page.getByText(`Source "${title}" added.`).waitFor();
}

/** Records one finding by hand with the "Record a finding" form, at grade C. */
export async function recordFinding(page, base, { topic, finding, matters, source, quote }) {
  await page.goto(`${base}/research`);
  await page.getByLabel("Topic", { exact: true }).fill(topic);
  await page.getByLabel("Finding", { exact: true }).fill(finding);
  await page.getByLabel("How strong the evidence is").selectOption({ label: "C: published or estimated" });
  await page.getByLabel("How much it matters (%)").fill(matters);
  await page.getByRole("checkbox", { name: source }).check();
  if (quote) {
    // The quote box sits in the "Page or quote" fold under the ticked source.
    const row = page.getByRole("checkbox", { name: source }).locator("xpath=ancestor::div[1]");
    await row.getByText("Page or quote", { exact: true }).click();
    await page.getByLabel(`Quote from ${source}`).fill(quote);
  }
  await page.getByRole("button", { name: "Record finding" }).click();
  await page.getByRole("heading", { name: topic }).or(page.getByText(topic, { exact: true })).first().waitFor();
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  for (const s of SOURCES) await addReference(page, base, s);
  for (const f of FINDINGS) await recordFinding(page, base, f);

  await page.goto(`${base}/home`);
  return made;
}
