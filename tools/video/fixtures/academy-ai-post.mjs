/**
 * For the Academy lesson on headlines (07.01): the demo business with a goal, three posts on
 * the calendar, and one of them already written by the AI team and waiting for the owner's
 * approval, so the Studio has a real headline to judge. Priya (a marketer) asks for the post
 * (under "Or make a post already on your calendar") with a vague line; the owner approves the brief; the e2e helper then writes the post as the
 * AI team would, with a scripted copywriter and QA team (FORMAT.md, "Fixtures": test data
 * only, said to be a demo answer in the film). Everything else goes through the app's own
 * screens.
 */
import { joinAsMarketer } from "./academy-join.mjs";
import { fixture as demoBusiness } from "./demo-business.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const GOAL = "30 family bookings for May";
/** The topic the scripted copywriter has words for (tests/e2e_ai_team.py, HERO). */
export const ASKED = "Five hill stations for a cool weekend";
/** What Priya typed in "Anything to say": too vague on purpose. */
export const SAID = "Hill stations for the summer.";

/** Topic, days from today, channel and format. */
const ENTRIES = [
  [ASKED, 12, "Instagram carousel"],
  ["Three days in Munnar", 15, "Instagram carousel"],
  ["Goa with the family this May", 18, "Instagram reel"],
];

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
  for (const [topic, offset, placement] of ENTRIES) {
    await plan.getByLabel("Topic").fill(topic);
    await plan.getByLabel("Day").fill(day(offset));
    await plan.getByLabel("Time").fill("10:00");
    await plan.getByLabel("Channel and format").selectOption({ label: placement });
    await plan.getByLabel("Goal it serves").selectOption({ label: GOAL });
    await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Likes, comments and shares per person" });
    await plan.getByRole("button", { name: "Add to calendar" }).click();
    await plan.getByText(`"${topic}" planned.`).waitFor();
  }

  // Priya asks; the owner approves. Nobody approves their own work.
  const writer = await joinAsMarketer(ctx, base, WRITER_EMAIL);

  await writer.goto(`${base}/studio`);
  // The posts already on the calendar sit under their own heading in "Make something".
  const planned = writer.getByTestId("from-calendar");
  const which = planned.getByLabel("Which post");
  const opener = planned.getByRole("button", { name: "Or make a post already on your calendar" });
  // A press before the page is ready does nothing, so press until the list shows.
  for (let i = 0; i < 20 && !(await which.isVisible()); i += 1) {
    if (await opener.count()) await opener.click();
    await writer.waitForTimeout(500);
  }
  const option = (await which.locator("option").allInnerTexts()).find((t) => t.includes(ASKED));
  await which.selectOption({ label: option });
  await planned.getByLabel("Anything to say (optional)").fill(SAID);
  await planned.getByRole("button", { name: "Make it for me" }).click();
  await writer.getByText("Your AI team drafted the brief and sent it for approval.", { exact: false }).waitFor();

  await page.goto(`${base}/studio`);
  await page.getByRole("link", { name: "Brief", exact: true }).first().click();
  await page.waitForURL(/\/studio\/briefs\//);
  await page.getByRole("button", { name: "Approve brief" }).click();
  await page.getByText("Approved. The main version can be written now.").waitFor();

  // The post, as the AI team would write and check it (a scripted copywriter and QA team).
  ctx.py("tests/e2e_ai_team.py", made.org, made.brand);

  await page.goto(`${base}/home`);
  return made;
}
