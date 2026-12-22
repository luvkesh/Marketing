/**
 * The budgeting explainer's business: "Sunrise Holidays" (demo-business) with a simulated
 * Meta Ads account whose own campaign spent over the last 30 days, sample orders on the
 * Sales page, and one budget for the whole company. Everything is demo data the app badges
 * as such, made through the app's own screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

/** "2026-12-20" in the business's time zone, `offset` days from today. */
export function day(offset = 0) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));
}

/** The first day of this month in the business's time zone. */
export function monthStart() {
  return `${day().slice(0, 8)}01`;
}

/** Fills and saves the "Make a budget" form, confirming the owner's second factor once. */
export async function makeBudget(page, base, { name, where = "brand", limit, period = "Each month", first = monthStart(), last }) {
  await page.goto(`${base}/budgets`);
  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name").fill(name);
    await make.getByLabel("Covers").selectOption(where);
    await make.getByLabel("Limit applies").selectOption({ label: period });
    await make.getByLabel("First day").fill(first);
    if (last) await make.getByLabel("Last day (optional)").fill(last);
    await make.getByLabel("Limit", { exact: true }).fill(String(limit));
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  const confirm = make.getByRole("link", { name: "Confirm it's you" });
  const made = page.getByText("Budget made. Spends in its currency and scope are held against it from now on.");
  await confirm.or(made).first().waitFor();
  if (await confirm.isVisible()) {
    await confirm.click();
    await page.getByLabel("Authentication code").fill("246810");
    await page.getByRole("button", { name: "Confirm" }).click();
    await page.waitForURL(/\/budgets$/);
    await fill();
    await make.getByRole("button", { name: "Make budget" }).click();
    await made.waitFor();
  }
}


/** Opens a brand page by its address segment (apps/web/lib/nav.ts). */
async function open(page, base, segment) {
  await page.goto(`${base}/${segment}`);
  await page.waitForLoadState("networkidle").catch(() => {});
}

/** A goal and one planned calendar entry for it, a month from now. */
async function planEntry(page, base, topic) {
  await open(page, base, "objectives");
  await page.getByLabel("Name", { exact: true }).fill("More bookings");
  await page.getByRole("button", { name: "Add goal" }).click();
  await page.getByText('Goal "More bookings" added.').waitFor();
  await open(page, base, "calendar");
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(topic);
  await plan.getByLabel("Day").fill(new Date(Date.now() + 30 * 86_400_000).toISOString().slice(0, 10));
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: "LinkedIn post" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "More bookings" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Return on ad spend (attributed)" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await plan.getByText(`"${topic}" planned.`).waitFor();
}

/** A marketer on the team, signed in on their own browser, on the same brand. */
async function marketer(ctx, page, base, email) {
  await open(page, base, "team");
  const form = page.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email").fill(email);
  await form.getByLabel("Role").selectOption("marketer");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await form.getByText(`Invitation for ${email} created.`).waitFor();
  const link = await form.getByLabel("Invitation link").inputValue();
  const writer = await (await ctx.browser.newContext({ baseURL: new URL(page.url()).origin })).newPage();
  writer.setDefaultTimeout(30_000);
  await writer.goto(link);
  await writer.getByLabel("Email").fill(email);
  await writer.getByRole("button", { name: "Sign in" }).click();
  await writer.waitForURL("**/invitations/**");
  await writer.getByRole("button", { name: "Accept and join" }).click();
  await writer.waitForURL("**/home");
  return writer;
}

/** The marketer writes a post and a channel version of it; the owner approves each step. */
async function approvedPost(page, writer, base, text) {
  await open(writer, base, "studio");
  // Today's Studio leads with the AI's creation box: writing by hand sits under "Your briefs".
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill("Hill stations are a short drive away");
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await writer.getByRole("button", { name: "Back to draft" }).waitFor();
  await page.goto(writer.url());
  await page.getByRole("button", { name: "Approve brief" }).click();
  await page.getByText("Approved. The main version can be written now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill("Cool hill towns for a long weekend.");
  await writer.getByLabel("Headline").fill("Escape to the hills");
  await writer.getByLabel("Main message").fill("The hills are a short drive away.");
  await writer.getByLabel("Text", { exact: true }).fill(text);
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();
  await page.goto(writer.url());
  await page.getByRole("button", { name: "Approve content" }).click();
  await page.getByText("Approved. Channel versions can be made now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Make a channel version" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  const copy = writer.getByLabel("Text", { exact: true });
  for (let i = 0; i < 15; i++) {
    await copy.fill(text);
    if ((await copy.inputValue()) === text) break;
    await writer.waitForTimeout(1_000);
  }
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  await page.goto(writer.url());
  await page.getByRole("button", { name: "Approve channel version" }).click();
  await page.getByText("Approved for this channel.").waitFor();
}

/** A drafted (not launched) ad campaign of ₹2,000 a day for a week; the film launches it. */
async function draftCampaign(page, base, name) {
  await open(page, base, "ads");
  const draft = page.getByRole("region", { name: "Draft a campaign" });
  await draft.getByLabel("Name", { exact: true }).fill(name);
  await draft.getByLabel("The idea behind it").fill("Hill-station posts bring cheap clicks from Delhi and Chandigarh.");
  await draft.getByLabel("Amount").fill("2000");
  const first = await draft.getByLabel("First day").inputValue();
  const last = new Date(`${first}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() + 6);
  await draft.getByLabel("Last day").fill(last.toISOString().slice(0, 10));
  await draft.getByLabel("What the ads should achieve").selectOption({ label: "Sales and bookings" });
  await draft.getByLabel("Why").fill("Hill-station posts drew the most saves this month; test them as ads.");
  await draft.getByLabel("Expected: it").selectOption({ label: "Is at most" });
  await draft.getByLabel("Expected: by or to").fill("12.50");
  await draft.getByRole("button", { name: "Draft campaign" }).click();
  await page.waitForURL(/\/ads\/[0-9a-f-]+$/);
}

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${org}/b/${brand}`;

  // A simulated Meta Ads account and the spend its own campaign reported for the last 30 days.
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await page.getByLabel("Display name").fill("Paid social");
  await page.getByLabel("Account ID").fill("act-sunrise");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(/"Paid social" connected\./).waitFor();
  const account = page.getByRole("region", { name: "Paid social account" });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(-30));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await account.getByText(/^Synced/).waitFor();

  // Sample orders, so the Money page has sales to set against the spend.
  await page.goto(`${base}/sales`);
  const sample = page.getByRole("region", { name: "Sample orders" });
  await sample.getByRole("button", { name: "Add sample orders" }).click();
  await sample.getByText(/^Added \d+ sample orders/).waitFor({ timeout: 60_000 });

  // One budget for the whole company; the film makes the brand's own.
  await makeBudget(page, base, { name: "Whole company", where: "org", limit: 300000 });

  // A week of ads, drafted from a post the team wrote and the owner approved.
  await planEntry(page, base, "Long weekend in the hills");
  const writer = await marketer(ctx, page, base, "writer@sunriseholidays.example");
  await approvedPost(page, writer, base, "Five hill stations a short drive from Delhi. Pick one, pack light and leave on Friday.");
  await writer.context().close();
  await draftCampaign(page, base, "Long weekend in the hills");

  // Credits: the Growth plan, set by the platform's operator.
  await setPlan(ctx.browser, new URL(page.url()).origin, "Sunrise Holidays", "Growth", org);

  await page.goto(`${base}/home`);
  return { org, brand };
}

/**
 * Puts the business on a plan with monthly credits, as the platform's operator does on the
 * admin pages (the stack must list `dev:operator@platform.test` in MOS_PLATFORM_ADMIN_SUBJECTS
 * and have run `mos.cli plans-sync`). Give `org` (the business's id) whenever the database may
 * hold more than one business called `company`: every video recorded in a run makes its own
 * "Sunrise Holidays", and the list's first match is then somebody else's.
 */
export async function setPlan(browser, baseURL, company, plan, org) {
  const ctx = await browser.newContext({ baseURL });
  const page = await ctx.newPage();
  try {
    await page.goto("/admin");
    await page.waitForURL("**/auth/dev?admin=1");
    await page.getByLabel("Email").fill("operator@platform.test");
    await page.getByLabel("Authentication code").fill("123456");
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL("**/admin");
    if (org) await page.goto(`/admin/tenants/${org}`);
    else await page.getByRole("link", { name: company }).first().click();
    await page.getByRole("heading", { name: company }).first().waitFor();
    await page.getByLabel("New plan").selectOption({ label: plan });
    await page.getByLabel("Reason for the change").fill("Demo business for the budgeting video");
    await page.getByRole("button", { name: "Change plan" }).click();
    await page.getByRole("heading", { name: `Plan: ${plan}` }).waitFor();
  } finally {
    await ctx.close();
  }
}
