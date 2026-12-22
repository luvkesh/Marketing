/**
 * For the Academy lesson on splitting work between people and the AI team: "Sunrise
 * Holidays" with Priya, the marketer (joined through an invitation link; a scene can film
 * her browser with `as:`), this season's goal, three planned posts and three briefs:
 * one Priya is still writing (a draft), one she has sent for review (the owner may approve
 * it), and one the owner wrote and sent for review. Priya may not approve, so nobody else
 * can approve the owner's own brief: its page offers approval only behind the tick
 * "I wrote this myself and I'm the only approver". Everything goes through the app's own
 * screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { dayFromNow, planEntry } from "./lib/studio.mjs";

export const PRIYA = "priya@sunriseholidays.example";
export const GOAL = "30 family bookings for May trips";
export const WAITING = "Kerala in May, with the kids";
export const DRAFT = "Goa long weekend for families";
export const OWN = "Munnar hill break, 3 days";

/** `person` starts a brief for the calendar entry with this topic; `send` sends it for review. */
export async function brief(person, base, topic, message, { send = false } = {}) {
  await person.goto(`${base}/studio`);
  await person.getByRole("button", { name: "Write a brief yourself" }).click();
  const entries = person.getByLabel("Calendar entry");
  const wanted = (await entries.locator("option").allTextContents()).find((t) => t.includes(topic));
  if (!wanted) throw new Error(`no calendar entry "${topic}" to write a brief for`);
  await entries.selectOption({ label: wanted });
  await person.getByLabel("Key messages (optional)").fill(message);
  await person.getByRole("button", { name: "Start brief" }).click();
  await person.waitForURL(/\/studio\/briefs\//);
  if (!send) return;
  await person.getByRole("button", { name: "Send for review" }).click();
  await person.getByRole("button", { name: "Back to draft" }).waitFor();
}

/** The owner invites `email` as a marketer; they open the link and join. Returns their page. */
export async function join(ctx, base, email) {
  const { page } = ctx;
  await page.goto(`${base}/team`);
  const invite = page.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email", { exact: true }).fill(email);
  await invite.getByLabel("Role").selectOption("marketer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await invite.getByText(`Invitation for ${email} created.`).waitFor();
  const link = await invite.getByLabel("Invitation link").inputValue();
  const person = await ctx.as(email);
  await person.goto(link);
  // The link asks for a sign-in first when its person is not signed in yet.
  const accept = person.getByRole("button", { name: "Accept and join" });
  const field = person.getByLabel("Email", { exact: true });
  await accept.or(field).first().waitFor();
  if (await field.isVisible()) {
    await field.fill(email);
    await person.getByRole("button", { name: "Sign in" }).click();
  }
  await accept.click();
  await person.waitForURL("**/home");
  return person;
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;
  const priya = await join(ctx, base, PRIYA);

  await planEntry(page, WAITING, "Facebook post", dayFromNow(14), { goal: GOAL });
  await planEntry(page, DRAFT, "Instagram post", dayFromNow(16), { goal: GOAL });
  await planEntry(page, OWN, "Facebook post", dayFromNow(18), { goal: GOAL });

  await brief(priya, base, WAITING, "Five days in Kerala for the family, with no hidden costs", { send: true });
  await brief(priya, base, DRAFT, "Four days in Goa over the long weekend, every transfer planned");
  await brief(page, base, OWN, "Three cool days in Munnar when Pune is at its hottest", { send: true });

  await priya.goto(`${base}/home`);
  await page.goto(`${base}/home`);
  return made;
}
