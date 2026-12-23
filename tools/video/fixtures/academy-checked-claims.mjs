/**
 * For the Academy lesson on words and claims (06.02): the demo business with the brand style
 * the lesson before it chose (06.01), its "never" words confirmed in Brand guidelines, one approved statement and one waiting for the
 * owner's approval, and a draft post that breaks the rules, already sent for checks, so the
 * film can show the rule checks refusing it. Everything goes through the app's own screens
 * (FORMAT.md, "Fixtures"). Priya writes; the owner approves.
 */
import { joinAsMarketer } from "./academy-join.mjs";
import { fixture as demoBusiness } from "./demo-business.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const GOAL = "30 family bookings for May";
export const TOPIC = "Goa with the family this May";
export const NEVER = "cheapest, guaranteed, No. 1, lowest prices";

/** Statement, small print, evidence. The first is approved; the second waits. */
const STATEMENTS = [
  ["No hidden costs: the price we quote is the price you pay.", "", "document: Sunrise price promise 2027 — signed by the owner"],
  ["Free cancellation up to 7 days before travel.", "T&Cs apply", "document: Sunrise booking policy 2027 — cancellation, page 2"],
];

/** A draft the rule checks must refuse: two "never" words and a figure no statement holds. */
const DRAFT = {
  idea: "A loud offer post for Goa in May.",
  headline: "India's No. 1 family holidays",
  message: "Goa this May, at the lowest prices.",
  text: "Lowest prices guaranteed. Up to 50% off Goa this May. Book today.",
};

function day(offset) {
  const d = new Date(Date.now() + 5.5 * 3_600_000 + offset * 86_400_000);
  return d.toISOString().slice(0, 10);
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await page.goto(`${base}/objectives`);
  await page.getByLabel("Name", { exact: true }).fill(GOAL);
  await page.getByRole("button", { name: "Add goal" }).click();
  await page.getByText(`Goal "${GOAL}" added.`).waitFor();

  await page.goto(`${base}/calendar`);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(TOPIC);
  await plan.getByLabel("Day").fill(day(10));
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: "Instagram carousel" });
  await plan.getByLabel("Goal it serves").selectOption({ label: GOAL });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Likes, comments and shares per person" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await plan.getByText(`"${TOPIC}" planned.`).waitFor();

  // Priya writes; the owner approves. Nobody approves their own work.
  const writer = await joinAsMarketer(ctx, base, WRITER_EMAIL);

  // The style Sunrise chose in the lesson before, so this lesson carries on from there.
  await page.goto(`${base}/guidelines`);
  await page.waitForLoadState("networkidle");
  await page.getByRole("radio", { name: "Mid-market" }).click();
  for (const trait of ["Warm", "Family", "Local"]) await page.getByRole("checkbox", { name: trait }).click();
  await page.getByLabel("In your own words").fill("Family holidays planned by a friend who has been there. No hidden costs.");
  await page.getByLabel("How pictures and videos should look").fill("Real families, morning light, no posed stock smiles.");
  await page.getByRole("button", { name: "Save the style" }).click();
  await page.getByText("See what your AI team is told").waitFor();

  // The "never" words: a confirmed section is what the checks read.
  await page.goto(`${base}/guidelines`);
  await page.getByText("Prohibited terminology", { exact: true }).first().click();
  await page.getByLabel("Prohibited terminology guideline").fill(NEVER);
  await page
    .locator("details", { has: page.getByLabel("Prohibited terminology guideline") })
    .getByRole("button", { name: "Confirm section" })
    .click();
  await page.getByText("1 of 17 sections confirmed", { exact: false }).waitFor();

  // Two statements from Priya; the owner approves the first.
  for (const [i, [text, small, evidence]] of STATEMENTS.entries()) {
    await writer.goto(`${base}/claims`);
    await writer.getByLabel("Statement", { exact: true }).last().fill(text);
    if (small) await writer.getByLabel("Required small print (optional)").last().fill(small);
    await writer.getByLabel("Evidence", { exact: true }).last().fill(evidence);
    await writer.getByRole("button", { name: "Save draft" }).click();
    await writer.getByText("Statement saved as a draft.").waitFor();
    await writer.getByRole("button", { name: "Send for approval" }).first().click();
    await writer.getByTestId("claim").getByText("Waiting for approval", { exact: true }).waitFor();
    if (i === 0) {
      await page.goto(`${base}/claims`);
      await page.getByRole("button", { name: "Approve", exact: true }).first().click();
      await page.getByTestId("claim").getByText("Approved", { exact: true }).waitFor();
    }
  }

  // A brief for the calendar entry, approved by the owner, then Priya's rule-breaking draft.
  await writer.goto(`${base}/studio`);
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Goa in May, planned for families");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await writer.getByRole("button", { name: "Back to draft" }).waitFor();
  await page.goto(writer.url());
  await page.getByRole("button", { name: "Approve brief" }).click();
  await page.getByText("Approved. The main version can be written now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill(DRAFT.idea);
  await writer.getByLabel("Headline").fill(DRAFT.headline);
  await writer.getByLabel("Main message").fill(DRAFT.message);
  await writer.getByLabel("Text", { exact: true }).fill(DRAFT.text);
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();

  await page.goto(`${base}/home`);
  return { ...made, content: new URL(writer.url()).pathname };
}
