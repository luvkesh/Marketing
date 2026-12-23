/**
 * For the Academy lesson on one brief and two posts (10.02): the course's business with its
 * goal and Priya (academy-may-team), two Instagram posts planned on the calendar for that
 * goal, a picture with its right to use recorded, and the first post's path through the Studio:
 * Priya's brief and main version, approved by the owner; the Instagram version, approved;
 * and the Facebook version, checked and waiting for the owner's yes. Priya writes and the
 * owner approves (nobody approves their own work). Through the app's own screens.
 */
import { fileURLToPath } from "node:url";

import { GOAL, PRIYA, day, fixture as mayTeam } from "./academy-may-team.mjs";

export const TOPIC = "Munnar with the kids: one clear price";
export const NEXT_TOPIC = "Goa with the kids: what the price includes";
export const PICTURE = "Misty hill road at sunrise";
const FILE = fileURLToPath(new URL("./assets/generated/misty-hill-road-at-sunrise.jpg", import.meta.url));

export const MESSAGE = "Munnar this May, planned for families. One price covers stay, transport and sightseeing. No hidden costs.";
export const KEY_MESSAGES = ["Munnar this May, planned for families", "One price covers stay, transport and sightseeing", "No hidden costs", "Next step: message us on WhatsApp"].join("\n");
export const INSTAGRAM =
  "Tea hills. Cool air. No surprises on the bill.\n\nMunnar this May, planned for families. One price covers stay, transport and sightseeing. No hidden costs.\n\nMessage us on WhatsApp for the day-by-day plan.\n\n#Munnar #FamilyHoliday #SummerHolidays";
export const FACEBOOK =
  "Planning the summer school holidays? Here is a Munnar trip planned for families, with one clear price.\n\nStay, transport and sightseeing are all covered, so the price you see is the price you pay. No hidden costs.\n\nMessage us on WhatsApp and we will send you the day-by-day plan.";

/** Plans one Instagram post for the goal; its number is the enquiries it brings when offered. */
async function plan(page, base, topic, date) {
  await page.goto(`${base}/calendar`);
  const form = page.getByRole("region", { name: "Plan an entry" });
  await form.getByLabel("Topic").fill(topic);
  await form.getByLabel("Day").fill(date);
  await form.getByLabel("Time").fill("10:00");
  await form.getByLabel("Channel and format").selectOption({ label: "Instagram post" });
  await form.getByLabel("Goal it serves").selectOption({ label: GOAL });
  const number = form.getByLabel("Number that shows if it worked");
  const offered = await number.locator("option").allTextContents();
  const wanted = ["Good leads", "Likes, comments and shares per person"].find((n) => offered.includes(n));
  if (wanted) await number.selectOption({ label: wanted });
  else await number.selectOption({ index: 1 });
  await form.getByRole("button", { name: "Add to calendar" }).click();
  await form.getByText(`"${topic}" planned.`).waitFor();
}

/** Uploads the picture to the Media library and records the brand's right to use it. */
async function picture(page, base) {
  await page.goto(`${base}/assets`);
  await page.getByLabel("Title", { exact: true }).first().fill(PICTURE);
  await page.getByLabel("Image", { exact: true }).setInputFiles(FILE);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByText("Uploaded and checked.").waitFor({ timeout: 30_000 });
  await page.getByTestId("asset").filter({ hasText: PICTURE }).getByRole("link", { name: PICTURE }).click();
  await page.getByText("Record the right to use").click();
  await page.getByRole("button", { name: "Save right to use" }).click();
  await page.getByText("Right to use saved.").waitFor();
}

/** Types the channel version's text once its editor has loaded, and saves it. */
async function channelVersion(writer, placement, text) {
  await writer.getByRole("link", { name: "Make a channel version" }).click();
  await writer.getByLabel("Channel and format").selectOption({ label: placement });
  await writer.getByRole("button", { name: "Continue" }).click();
  const copy = writer.getByLabel("Text", { exact: true });
  // Typing before the editor has loaded can leave the old text in the field.
  for (let i = 0; i < 15; i++) {
    await copy.fill(text);
    if ((await copy.inputValue()) === text) break;
    await writer.waitForTimeout(1000);
  }
  await writer.getByLabel(`Use ${PICTURE}`).check();
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
}

export async function fixture(ctx) {
  const made = await mayTeam(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;
  const priya = await ctx.as(PRIYA);

  await picture(page, base);
  await plan(page, base, TOPIC, day(6));

  // The brief: Priya writes it from the calendar entry, the owner approves it.
  await priya.goto(`${base}/studio`);
  await priya.getByRole("button", { name: "Write a brief yourself" }).click();
  const entries = priya.getByLabel("Calendar entry");
  const wanted = (await entries.locator("option").allTextContents()).find((t) => t.includes(TOPIC));
  await entries.selectOption({ label: wanted });
  await priya.getByLabel("Key messages (optional)").fill(KEY_MESSAGES);
  await priya.getByRole("button", { name: "Start brief" }).click();
  await priya.waitForURL(/\/studio\/briefs\//);
  await priya.getByRole("button", { name: "Send for review" }).click();
  await priya.getByRole("button", { name: "Back to draft" }).waitFor();
  await page.goto(priya.url());
  await page.getByRole("button", { name: "Approve brief" }).click();
  await page.getByText("Approved. The main version can be written now.").waitFor();

  // The main version: the message and its facts, once.
  await priya.reload();
  await priya.getByRole("link", { name: "Write it yourself" }).click();
  await priya.getByLabel("The idea").fill("A Munnar family holiday where the price you see is the price you pay.");
  await priya.getByLabel("Headline").fill("Munnar with the kids, one clear price");
  await priya.getByLabel("Main message").fill(MESSAGE);
  await priya.getByLabel("Text", { exact: true }).fill(`${MESSAGE} Message us on WhatsApp for the day-by-day plan.`);
  await priya.getByRole("button", { name: "Save version" }).click();
  await priya.waitForURL(/\/studio\/content\//);
  await priya.getByRole("button", { name: "Send for checks" }).click();
  await priya.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();
  const main = priya.url();
  await page.goto(main);
  await page.getByRole("button", { name: "Approve content" }).click();
  await page.getByText("Approved. Channel versions can be made now.").waitFor();

  // The Instagram version: written, checked and approved.
  await priya.reload();
  await channelVersion(priya, "Instagram post", INSTAGRAM);
  await page.goto(priya.url());
  await page.getByRole("button", { name: "Approve channel version" }).click();
  await page.getByText("Approved for this channel.").waitFor();

  // The Facebook version, from the same main version: checked, waiting for the owner's yes.
  await priya.goto(main);
  await channelVersion(priya, "Facebook post", FACEBOOK);
  const facebook = priya.url();

  // The next post on the calendar has no brief yet, so "Make a post for me" offers it.
  await plan(page, base, NEXT_TOPIC, day(9));

  await page.goto(`${base}/home`);
  return { ...made, main: main.split("/").pop(), facebook: facebook.split("/").pop() };
}
