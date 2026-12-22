/**
 * For the Academy lessons on email (14.01, 14.02): the enquiries business (sample contacts
 * who agreed to email, academy-enquiries.mjs) with email work under way:
 * - the goal "30 family bookings for May trips", and two entries on the Calendar that serve
 *   it: a campaign email and a newsletter;
 * - the campaign email written in the Studio by Priya, the marketer, and approved by the
 *   owner at each step (the one who makes a thing never gives it the final yes);
 * - a Simulated email provider, so the Email page shows "Write a campaign" and who would
 *   get it.
 * The Studio steps are those of apps/web/e2e/studio-helpers.ts as the Studio is today
 * ("Write a brief yourself", "Write it yourself"). Everything goes through the app's own
 * screens (FORMAT.md, "Fixtures"). Nothing is sent.
 */
import { fixture as enquiries } from "./academy-enquiries.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const GOAL = "30 family bookings for May trips";
export const CAMPAIGN_TOPIC = "Goa in May: family trips, ask for a quote";
export const NEWSLETTER_TOPIC = "Summer holiday ideas for families";
const TEXT =
  "You asked us for family trip ideas, so here is one for May. Goa, four nights: flights, hotel and transfers in one price, with no hidden costs. 12 seats are left. Ask for your quote and we will call you back.";

function day(offset) {
  return new Date(Date.now() + 5.5 * 3_600_000 + offset * 86_400_000).toISOString().slice(0, 10);
}

async function entry(page, base, topic, offset, placement) {
  await page.goto(`${base}/calendar`);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(topic);
  await plan.getByLabel("Day").fill(day(offset));
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: placement });
  await plan.getByLabel("Goal it serves").selectOption({ label: GOAL });
  const number = plan.getByLabel("Number that shows if it worked");
  const labels = await number.locator("option").allTextContents();
  if (labels.includes("Qualified leads")) await number.selectOption({ label: "Qualified leads" });
  else await number.selectOption({ index: 1 });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await plan.getByText(`"${topic}" planned.`).waitFor();
}

export async function fixture(ctx) {
  const made = await enquiries(ctx);
  const { page: owner } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await owner.goto(`${base}/objectives`);
  await owner.getByLabel("Name", { exact: true }).fill(GOAL);
  await owner.getByRole("button", { name: "Add goal" }).click();
  await owner.getByText(`Goal "${GOAL}" added.`).waitFor();
  await entry(owner, base, NEWSLETTER_TOPIC, 9, "Email newsletter");
  await entry(owner, base, CAMPAIGN_TOPIC, 3, "Email campaign email");

  // Priya writes; the owner approves. Nobody approves their own work.
  await owner.goto(`${base}/team`);
  const invite = owner.getByRole("region", { name: "Invite someone" });
  await invite.getByLabel("Email", { exact: true }).fill(WRITER_EMAIL);
  await invite.getByLabel("Role").selectOption("marketer");
  await invite.getByRole("button", { name: "Create invitation" }).click();
  await invite.getByText(`Invitation for ${WRITER_EMAIL} created.`).waitFor();
  const link = await invite.getByLabel("Invitation link").inputValue();
  const writer = await ctx.as(WRITER_EMAIL);
  await writer.goto(link);
  await writer.getByLabel("Email", { exact: true }).fill(WRITER_EMAIL);
  await writer.getByRole("button", { name: "Sign in" }).click();
  await writer.waitForURL("**/invitations/**");
  await writer.getByRole("button", { name: "Accept and join" }).click();
  await writer.waitForURL("**/home");

  await writer.goto(`${base}/studio`);
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  const entries = writer.getByLabel("Calendar entry");
  const wanted = (await entries.locator("option").allTextContents()).find((t) => t.includes(CAMPAIGN_TOPIC));
  if (wanted) await entries.selectOption({ label: wanted });
  else await entries.selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Goa in May for families, one price, no hidden costs");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await writer.getByRole("button", { name: "Back to draft" }).waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await owner.getByText("Approved. The main version can be written now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill("A May family trip to Goa, for people who asked us for trip ideas.");
  await writer.getByLabel("Headline").fill("Goa in May, one price for the whole family");
  await writer.getByLabel("Main message").fill("You asked for family trip ideas. Here is one for May.");
  await writer.getByLabel("Text", { exact: true }).fill(TEXT);
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve content" }).click();
  await owner.getByText("Approved. Channel versions can be made now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Make a channel version" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  const copy = writer.getByLabel("Text", { exact: true });
  // Typing before the editor has loaded can leave the old text in the field.
  for (let i = 0; i < 15; i++) {
    await copy.fill(TEXT);
    if ((await copy.inputValue()) === TEXT) break;
    await writer.waitForTimeout(1000);
  }
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve channel version" }).click();
  await owner.getByText("Approved for this channel.").waitFor();

  // The practice email provider.
  await owner.goto(`${base}/integrations`);
  // A form filled and pressed before the page is ready saves nothing: on a busy machine
  // that takes a few seconds.
  await owner.waitForLoadState("networkidle").catch(() => {});
  await owner.getByLabel("Platform").selectOption({ label: "Simulated email" });
  await owner.getByLabel("Display name").fill("Sunrise Holidays email");
  await owner.getByLabel("Account ID").fill("sunrise-holidays-email");
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await owner.getByText('"Sunrise Holidays email" connected.').waitFor();

  await owner.goto(`${base}/home`);
  return made;
}
