/**
 * For the Academy lessons on customer messages and reviews (15.01 to 16.02): Sunrise Holidays
 * with practice accounts connected, so the Inbox, Comments & messages, Reviews and What
 * customers say pages show work instead of "Nothing is waiting":
 * - a Simulated Instagram page with comments under its posts (questions, praise, complaints,
 *   spam, and the ones a rule sends to a person), read as its sync would
 *   (tests/e2e_seed_comments.py);
 * - a Simulated WhatsApp number with two customer messages (a fares question and a STOP),
 *   read the same way (tests/e2e_whatsapp_messages.py);
 * - Simulated Google Business and Google Play reviews, read by the account's own
 *   "Sync now" on Connected accounts.
 * Everything is demo data (the app badges it) and goes through the app's own screens and the
 * e2e helpers (FORMAT.md, "Fixtures"). Nothing is sent or replied to.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

export const INSTAGRAM = "sunrise-holidays-ig";
export const WHATSAPP = "sunrise-holidays-wa";

function day(offset) {
  return new Date(Date.now() + 5.5 * 3_600_000 + offset * 86_400_000).toISOString().slice(0, 10);
}

async function connect(page, platform, name, ref) {
  await page.getByLabel("Platform").selectOption({ label: platform });
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Account ID").fill(ref);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(`"${name}" connected.`).waitFor();
}

/** Reads the account's reviews of the last `days` days with its own "Sync now". */
async function readReviews(page, name, days) {
  const account = page.getByRole("region", { name: `${name} account` });
  await account.getByText("Sync numbers").click();
  await account.getByLabel("Data").selectOption("reviews");
  await account.getByLabel("From").fill(day(-days));
  await account.getByLabel("To").fill(day(0));
  await account.getByRole("button", { name: "Sync now" }).click();
  await account.getByText(/^Synced/).waitFor();
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  await page.goto(`${base}/integrations`);
  await connect(page, "Simulated Instagram", "Sunrise Holidays Instagram", INSTAGRAM);
  ctx.py("tests/e2e_seed_comments.py", made.org, made.brand, INSTAGRAM);

  await connect(page, "Simulated WhatsApp", "Sunrise Holidays WhatsApp", WHATSAPP);
  ctx.py("tests/e2e_whatsapp_messages.py", "read", made.org, made.brand);

  await connect(page, "Simulated Google Business reviews", "Sunrise Holidays on Google", "sunrise-holidays-pune");
  await readReviews(page, "Sunrise Holidays on Google", 28);
  await connect(page, "Simulated Google Play reviews", "Sunrise Holidays app", "com.sunriseholidays.app");
  await readReviews(page, "Sunrise Holidays app", 7);

  await page.goto(`${base}/home`);
  return made;
}
