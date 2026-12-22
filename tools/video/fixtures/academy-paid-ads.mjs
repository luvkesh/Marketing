/**
 * For the Academy lessons on paid ads, budgets and costs (18.01 to 20.02): Sunrise Holidays
 * (demo-business) in the middle of its May campaign, so the Ads, Budgets, Money, Sales,
 * Costs and Plan & usage pages show work instead of "nothing yet":
 * - the season's goal, "30 family bookings for May trips";
 * - two practice ad accounts (Simulated Meta Ads, synced for the last 30 days, and Simulated
 *   Google Ads), and sample orders on Sales, all badged "Demo data" by the app;
 * - three hard budgets: ₹60,000 in total for the campaign and, inside it, ₹35,000 for the
 *   meta_ads channel and ₹15,000 for the google_ads channel, each made by the owner after
 *   confirming it's them (the ₹10,000 left is the plan's money for creators);
 * - a Facebook post about May family holidays, written by Priya (a marketer) and approved by
 *   the owner at each step, with its picture;
 * - two paid campaigns for parents in Pune and Mumbai, drafted from that post and launched
 *   by the owner: "May family holidays" on the Meta practice account (₹1,000 a day for 28
 *   days) and "May family holidays: search" on the Google practice account (₹15,000 in
 *   total), each with the most it can cost set aside in the budgets over it and its first
 *   days of spend read from the simulated platform;
 * - the Growth plan, set by the platform's operator, so Plan & usage shows credits.
 * Everything goes through the app's own screens (FORMAT.md, "Fixtures"). Nothing real is
 * spent: the ad platform is the app's simulated one.
 */
import { fileURLToPath } from "node:url";

import { fixture as demoBusiness } from "./demo-business.mjs";
import { dayFromNow, marketer, picture, planEntry } from "./lib/studio.mjs";

export const GOAL = "30 family bookings for May trips";
export const CAMPAIGN = "May family holidays";
export const SEARCH_CAMPAIGN = "May family holidays: search";
export const META_ACCOUNT = "Sunrise Holidays ads";
export const GOOGLE_ACCOUNT = "Sunrise Holidays search";
export const PRIYA = "priya@sunriseholidays.example";
/** Days of the campaign's spend the simulated platform has reported by the time of filming. */
export const SPENT_DAYS = 6;

// The landing page's own example picture of a hill-station sunrise (made for this product).
const HILLS = fileURLToPath(new URL("../../../apps/web/public/landing/plan/travel-ad.webp", import.meta.url));

/** "2026-12-20" in the business's time zone, `offset` days from today. */
export function day(offset = 0) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(Date.now() + offset * 86_400_000));
}

/** The next 15 April at least 45 days away, as YYYY-MM-DD (the campaign's last day). */
export function deadline() {
  const year = Number(day().slice(0, 4));
  return `${year}-04-15` > day(45) ? `${year}-04-15` : `${year + 1}-04-15`;
}

/** Connects a practice (simulated) account by its ID; syncs its numbers when `from` is set. */
async function practiceAccount(page, base, { platform, name, id, from }) {
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: platform });
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Account ID").fill(id);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(new RegExp(`"${name}" connected\\.`)).first().waitFor();
  if (from === undefined) return;
  const account = page.getByRole("region", { name: `${name} account` });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("From").fill(day(from));
  await account.getByLabel("To").fill(day(-1));
  await account.getByRole("button", { name: "Sync now" }).click();
  await account.getByText(/^Synced/).waitFor();
}

/** Fills and saves "Make a budget", confirming the owner's second factor the first time. */
async function makeBudget(page, base, { name, limit, first, last, channel }) {
  await page.goto(`${base}/budgets`);
  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name").fill(name);
    await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
    await make.getByLabel("First day").fill(first);
    await make.getByLabel("Last day (optional)").fill(last);
    await make.getByLabel("Limit", { exact: true }).fill(String(limit));
    if (channel) {
      const field = make.getByLabel("Channel (optional)");
      if (!(await field.isVisible())) await make.getByText("Channel, campaign, currency and more").click();
      await field.fill(channel);
    }
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  const confirm = make.getByRole("link", { name: "Confirm it's you" });
  const made = page.getByText("Budget made. Spends in its currency and scope are held against it from now on.");
  await confirm.or(made).first().waitFor();
  if (await confirm.isVisible()) {
    await confirm.click();
    await page.getByLabel("Authentication code").fill(process.env.MOS_VIDEO_STEP_UP_CODE || "246810");
    await page.getByRole("button", { name: "Confirm" }).click();
    await page.waitForURL(/\/budgets$/);
    await fill();
    await make.getByRole("button", { name: "Make budget" }).click();
    await made.waitFor();
  }
}

/**
 * Priya writes the brief, the post and its Facebook version; the owner approves each step
 * (the one who makes a thing never gives it the final yes). The same path as the e2e tests
 * (apps/web/e2e/studio-helpers.ts).
 */
async function approvedPost(owner, writer, base, { message, idea, headline, text, media }) {
  await writer.goto(`${base}/studio`);
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill(message);
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await writer.getByRole("button", { name: "Back to draft" }).waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await owner.getByText("Approved. The main version can be written now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill(idea);
  await writer.getByLabel("Headline").fill(headline);
  await writer.getByLabel("Main message").fill(message);
  await writer.getByLabel("Text", { exact: true }).fill(text);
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
    await copy.fill(text);
    if ((await copy.inputValue()) === text) break;
    await writer.waitForTimeout(1000);
  }
  for (const title of media) await writer.getByLabel(`Use ${title}`).check();
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve channel version" }).click();
  await owner.getByText("Approved for this channel.").waitFor();
}

/**
 * Drafts a paid campaign from the approved post, for parents in Pune and Mumbai. `budget`
 * is { kind: "Each day" | "In total", amount, days }.
 */
async function draftCampaign(page, base, { name, account, aim, link, idea, ages, languages = true, budget, why, expected }) {
  await page.goto(`${base}/ads`);
  const draft = page.getByRole("region", { name: "Draft a campaign" });
  await draft.getByLabel("Name", { exact: true }).fill(name);
  await draft.getByLabel("Ad account").selectOption({ label: account });
  await draft.getByLabel("What the ads should achieve").selectOption({ label: aim });
  await draft.getByLabel("Where the ad links to").fill(link);
  await draft.getByLabel("The idea behind it").fill(idea);
  await draft.getByText("Who sees the ads", { exact: true }).click();
  await draft.getByRole("button", { name: "Remove India" }).click();
  await draft.getByLabel("Kind of place").selectOption({ label: "A city in India" });
  await draft.getByLabel("State").selectOption({ label: "Maharashtra" });
  for (const city of ["Pune", "Mumbai"]) {
    await draft.getByLabel("City").fill(city);
    await draft.getByRole("button", { name: "Add place" }).click();
  }
  // Google takes no languages; the form starts with English ticked (for Meta).
  if (!languages) await draft.getByLabel("English", { exact: true }).uncheck();
  if (ages) {
    await draft.getByLabel("Youngest age").fill(String(ages[0]));
    await draft.getByLabel("Oldest age").fill(String(ages[1]));
  }
  await draft.getByLabel("Budget", { exact: true }).selectOption({ label: budget.kind });
  await draft.getByLabel("Amount").fill(String(budget.amount));
  const first = await draft.getByLabel("First day").inputValue();
  const last = new Date(`${first}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() + budget.days - 1);
  await draft.getByLabel("Last day").fill(last.toISOString().slice(0, 10));
  await draft.getByLabel("Why").fill(why);
  await draft.getByLabel("Expected: it").selectOption({ label: "Is at most" });
  await draft.getByLabel("Expected: by or to").fill(String(expected));
  await draft.getByRole("button", { name: "Draft campaign" }).click();
  await page.waitForURL(/\/ads\/[0-9a-f-]+$/);
}

/**
 * The owner launches the draft. A recording stack runs no workflow worker, so the launch is
 * then carried out the way the browser tests do it (apps/api/tests/e2e_ads.py: the same
 * engine, on the simulated platform), and the platform's spend for the first `days` days
 * is read, so the campaign's page shows money spent, final and estimated.
 */
async function launch(ctx, org, days) {
  const { page } = ctx;
  await page.getByRole("button", { name: "Launch campaign" }).click();
  const status = page.getByTestId("ad-campaign-status");
  await status.getByText("Launching").waitFor();
  const id = new URL(page.url()).pathname.split("/").pop();
  ctx.py("tests/e2e_ads.py", "launch", org, id);
  await page.reload();
  await status.getByText("Active").waitFor();
  if (days) {
    ctx.py("tests/e2e_ads.py", "spend", org, id, String(days));
    await page.reload();
  }
  return id;
}

/**
 * Puts this business on the Growth plan (monthly credits), as the platform's operator does
 * on the admin pages. It opens the business by its id, never by its name: on a database
 * with other businesses called "Sunrise Holidays" the newest one is not always this one.
 */
async function growthPlan(browser, baseURL, org) {
  const context = await browser.newContext({ baseURL });
  const page = await context.newPage();
  page.setDefaultTimeout(30_000);
  try {
    await page.goto("/admin");
    await page.waitForURL("**/auth/dev?admin=1");
    await page.getByLabel("Email").fill("operator@platform.test");
    await page.getByLabel("Authentication code").fill("123456");
    await page.getByRole("button", { name: "Sign in" }).click();
    await page.waitForURL("**/admin");
    await page.goto(`/admin/tenants/${org}`);
    await page.getByLabel("New plan").selectOption({ label: "Growth" });
    await page.getByLabel("Reason for the change").fill("Demo business for the Academy lessons on costs");
    await page.getByRole("button", { name: "Change plan" }).click();
    await page.getByRole("heading", { name: "Plan: Growth" }).waitFor();
  } finally {
    await context.close();
  }
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page, browser } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await practiceAccount(page, base, { platform: "Simulated Meta Ads", name: META_ACCOUNT, id: "act-sunrise", from: -30 });
  await practiceAccount(page, base, { platform: "Simulated Google Ads", name: GOOGLE_ACCOUNT, id: "ggl-sunrise" });

  // Sample orders, so Money and Sales have the business's own sales to set against the spend.
  await page.goto(`${base}/sales`);
  const sample = page.getByRole("region", { name: "Sample orders" });
  await sample.getByRole("button", { name: "Add sample orders" }).click();
  await sample.getByText(/^Added \d+ sample orders/).waitFor({ timeout: 240_000 });

  await makeBudget(page, base, { name: "May family trips campaign", limit: 60000, first: day(), last: deadline() });
  await makeBudget(page, base, { name: "Meta ads for May", limit: 35000, first: day(), last: deadline(), channel: "meta_ads" });
  await makeBudget(page, base, { name: "Google ads for May", limit: 15000, first: day(), last: deadline(), channel: "google_ads" });

  await picture(page, "Hill station sunrise", HILLS);
  await planEntry(page, "May family holidays", "Facebook post", dayFromNow(10), { goal: GOAL });
  const writer = await marketer(browser, page, PRIYA);
  await approvedPost(page, writer, base, {
    message: "One price for the whole family, no hidden costs",
    idea: "Parents want the May holiday sorted in one message, with the full price up front.",
    headline: "May holidays, one clear price",
    text: "Goa or Munnar with the kids this May: stay, transfers and breakfast in one price. No hidden costs. Ask us for the day-by-day plan.",
    media: ["Hill station sunrise"],
  });
  await writer.context().close();

  // Google first, so the Meta campaign, the one most lessons open, is the newest.
  await draftCampaign(page, base, {
    name: SEARCH_CAMPAIGN,
    account: `Simulated Google Ads: ${GOOGLE_ACCOUNT}`,
    aim: "Show up in Google searches",
    link: "https://sunriseholidays.example/may-family-holidays",
    idea: "Parents in Pune and Mumbai who search for a family holiday in May find one clear price with no hidden costs.",
    languages: false,
    budget: { kind: "In total", amount: 15000, days: 28 },
    why: "Parents who search for a May family holiday are already planning one; be there when they look.",
    expected: 25,
  });
  const search = await launch(ctx, made.org, SPENT_DAYS);
  await draftCampaign(page, base, {
    name: CAMPAIGN,
    account: `Simulated Meta Ads: ${META_ACCOUNT}`,
    aim: "Visits to your website",
    link: "https://sunriseholidays.example/may-family-holidays",
    idea: "Parents in Pune and Mumbai planning the summer holidays will click through for one clear price with no hidden costs.",
    ages: [28, 50],
    budget: { kind: "Each day", amount: 1000, days: 28 },
    why: "Our May family posts drew the most saves from parents; put the best one in front of more families in Pune and Mumbai.",
    expected: 15,
  });
  const campaign = await launch(ctx, made.org, SPENT_DAYS);

  await growthPlan(browser, new URL(page.url()).origin, made.org);
  await page.goto(`${base}/home`);
  return { ...made, campaign, search };
}
