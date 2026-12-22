/**
 * The Academy course's business with its first customer groups written down (lesson 04.02):
 * everything in academy-research-sources (two sources and two findings on Research), plus two
 * groups on the Customer groups page, one main and one niche, each described by its
 * situation and need. Both go in through the page's own "New customer group" form.
 *
 * The question the lesson before asked the AI researcher is on the questions list as
 * answered, with its findings waiting for a person. tests/e2e_research_question.py puts it
 * there with a scripted answer (test data: the answer itself is never opened in a film).
 */
import { fixture as researchSources } from "./academy-research-sources.mjs";

export const GROUPS = [
  {
    name: "Young families, first beach trip",
    role: "Main customers",
    places: "Pune, Mumbai",
    needs: "A safe, easy beach week with small children",
    speak: "Calm and practical, like a parent who has done this trip",
    feel: "Relaxed, and sure they chose well",
  },
  {
    name: "Three generations, one trip",
    role: "Niche customers",
    places: "Pune, Mumbai",
    needs: "Short walks, ground-floor rooms and meals everyone can eat",
    speak: "Warm and respectful, with every practical detail up front",
    feel: "Looked after, from the youngest to the eldest",
  },
];

/** The question lesson 04.01 typed for the AI researcher. */
export const ASKED = "What do families with young children ask about or worry about before they book a beach trip?";

/** Saves one group with the Customer groups page's own form. */
export async function addGroup(page, base, g) {
  await page.goto(`${base}/audiences`);
  await page.getByLabel("Name", { exact: true }).fill(g.name);
  await page.getByLabel("Main or niche").selectOption({ label: g.role });
  await page.getByLabel("Places").fill(g.places);
  await page.getByLabel("Needs", { exact: true }).fill(g.needs);
  await page.getByLabel("How to speak to them").fill(g.speak);
  await page.getByLabel("How they should feel").fill(g.feel);
  await page.getByRole("button", { name: "Save group" }).click();
  await page.getByRole("link", { name: g.name }).or(page.getByRole("heading", { name: g.name })).first().waitFor();
}

export async function fixture(ctx) {
  const made = await researchSources(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  for (const g of GROUPS) await addGroup(page, base, g);
  ctx.py("tests/e2e_research_question.py", made.org, made.brand, ASKED);

  await page.goto(`${base}/home`);
  return made;
}
