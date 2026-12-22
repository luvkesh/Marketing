/**
 * The Academy course's business with its people (lessons 10.01 to 12.02): Sunrise Holidays
 * (demo-business) with this season's goal on the Goals page, "30 family bookings for May
 * trips" by the next 15 April with a spending limit of INR 60,000 (the same goal as
 * academy-may-campaign), and Priya, the marketer, who has joined through an invitation link.
 * Priya makes and submits work; the owner approves it (nobody approves their own work).
 * Everything goes through the app's own screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const GOAL = "30 family bookings for May trips";
export const LIMIT = "Spend at most INR 60,000 on this campaign";
export const PRIYA = "priya@sunriseholidays.example";

const INDIA = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" });

/** A day `days` from today in India, as YYYY-MM-DD. */
export function day(days = 0) {
  return INDIA.format(new Date(Date.now() + days * 86_400_000));
}

/** The next 15 April at least a week away, as YYYY-MM-DD (the campaign's last day). */
export function deadline() {
  const year = Number(day().slice(0, 4));
  return `${year}-04-15` > day(7) ? `${year}-04-15` : `${year + 1}-04-15`;
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  // This season's goal, with its last day and the limit it must respect.
  await page.goto(`${base}/objectives`);
  await page.getByLabel("Name", { exact: true }).fill(GOAL);
  await page.getByLabel("Kind of goal").selectOption({ label: "Sales" });
  await page.getByLabel("To", { exact: true }).fill(deadline());
  await page.getByText("More options", { exact: true }).click();
  await page.getByLabel("Priority").selectOption("1");
  await page.getByLabel("Describe the limit").fill(LIMIT);
  await page.getByRole("button", { name: "Add goal" }).click();
  await page.getByText(`Goal "${GOAL}" added.`).waitFor();

  // Priya joins as a marketer: the owner invites her, she opens the link and accepts.
  await page.goto(`${base}/team`);
  const invite = page.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email", { exact: true }).fill(PRIYA);
  await invite.getByLabel("Role").selectOption("marketer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await invite.getByText(`Invitation for ${PRIYA} created.`).waitFor();
  const link = await invite.getByLabel("Invitation link").inputValue();
  const priya = await ctx.as(PRIYA);
  await priya.goto(link);
  // The link asks for a sign-in first when its person is not signed in yet.
  const accept = priya.getByRole("button", { name: "Accept and join" });
  const email = priya.getByLabel("Email", { exact: true });
  await accept.or(email).first().waitFor();
  if (await email.isVisible()) {
    await email.fill(PRIYA);
    await priya.getByRole("button", { name: "Sign in" }).click();
  }
  await accept.click();
  await priya.waitForURL("**/home");

  await page.goto(`${base}/home`);
  return made;
}
