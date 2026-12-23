/**
 * The business the content creation explainer starts from: the demo business with a goal,
 * a few Instagram posts on the calendar, a marketer (Priya), three pictures in the Media
 * library, festivals for the Studio to catch, and two posts the AI team wants to publish
 * waiting in Approvals. Everything goes through the app's own screens, apart from the
 * waiting posts, which the e2e helper makes as the AI team would (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const GOAL = "More holiday bookings";

/** Topic, days from today, channel and format, the number that shows it worked. */
const ENTRIES = [
  ["Five hill stations for a cool weekend", 3, "Instagram carousel", "Likes, comments and shares per person"],
  ["Goa in January: what to pack", 5, "Instagram reel", "Likes, comments and shares per person"],
  ["Three days in Munnar", 8, "Instagram carousel", "Likes, comments and shares per person"],
];

/** Pictures made in the Media library before recording. Each prompt holds its sample
 * picture's name (fixtures/assets/generated/<slug>.jpg). */
const PICTURES = [
  ["Misty hill road at sunrise", "Misty hill road at sunrise, a winding road through green tea hills"],
  ["Chai on a cottage balcony", "Chai on a cottage balcony, misty mountains behind"],
  ["Cottage at dusk", "Cottage at dusk, warm windows among pine trees"],
];

/** Posts the AI team wants to publish, waiting for a yes (tests/e2e_seed_approval.py). */
const WAITING = [
  "Goa in January: what to pack. Sunny days, light layers and one good hat. Our checklist is in the reel.",
  "Weekend getaway deals: three hill stations, one easy weekend. Book by Friday.",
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
  for (const [topic, offset, placement, number] of ENTRIES) {
    await plan.getByLabel("Topic").fill(topic);
    await plan.getByLabel("Day").fill(day(offset));
    await plan.getByLabel("Time").fill("10:00");
    await plan.getByLabel("Channel and format").selectOption({ label: placement });
    await plan.getByLabel("Goal it serves").selectOption({ label: GOAL });
    await plan.getByLabel("Number that shows if it worked").selectOption({ label: number });
    await plan.getByRole("button", { name: "Add to calendar" }).click();
    await plan.getByText(`"${topic}" planned.`).waitFor();
  }

  // Priya writes; the owner approves. Nobody approves their own work.
  await page.goto(`${base}/team`);
  const invite = page.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email").fill(WRITER_EMAIL);
  await invite.getByLabel("Role").selectOption("marketer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await invite.getByText(`Invitation for ${WRITER_EMAIL} created.`).waitFor();
  const link = await invite.getByLabel("Invitation link").inputValue();
  const writer = await ctx.as(WRITER_EMAIL);
  await writer.goto(link);
  // The invitation asks its person to sign in again, then to accept.
  await writer.getByLabel("Email").fill(WRITER_EMAIL);
  await writer.getByRole("button", { name: "Sign in" }).click();
  await writer.waitForURL("**/invitations/**");
  await writer.getByRole("button", { name: "Accept and join" }).click();
  await writer.waitForURL("**/home");

  await writer.goto(`${base}/assets`);
  for (const [title, prompt] of PICTURES) {
    await writer.getByLabel("Title", { exact: true }).nth(1).fill(title);
    await writer.getByLabel("Describe the image").fill(prompt);
    await writer.getByRole("button", { name: "Generate" }).click();
    await writer.getByText(`Made "${title}".`, { exact: false }).waitFor({ timeout: 30_000 });
  }

  // Festivals ahead, for "Caught for you".
  await page.goto(`${base}/festivals`);
  await page.getByRole("button", { name: /^Add .*\(\d+\)$/ }).first().click();
  await page.getByText("Starter date").first().waitFor();

  for (const text of WAITING) ctx.py("tests/e2e_seed_approval.py", made.org, made.brand, text);
  await page.goto(`${base}/home`);
  return made;
}
