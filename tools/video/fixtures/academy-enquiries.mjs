/**
 * For the Academy lessons on enquiries, leads and permission (13.01 to 14.02): Sunrise
 * Holidays with people on its Contacts and Leads pages instead of "No leads yet":
 * - six sample contacts (families in Pune and Mumbai), each added through "Add a contact"
 *   with how they agreed: a sign-up form (20 points on Leads), a sign-up confirmed by a
 *   link (30), or told to a person (no score);
 * - a Simulated WhatsApp number whose two sample customers wrote in (Asha asks about fares,
 *   Ravi sends STOP), read as the account's sync would (tests/e2e_whatsapp_messages.py).
 *   Asha is also a contact who agreed twice and wrote once, so she is the hot lead;
 * - three tracked links (Instagram, WhatsApp, the Google listing), each opened a few times,
 *   so Links & bio page shows clicks.
 * Everything is sample data (the app badges it "Demo data") and goes through the app's own
 * screens and the e2e helper (FORMAT.md, "Fixtures"). Nothing is sent.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

const NOTICE = "2026-12";
/** Name, email, phone, tags, how they agreed, how we know. Asha's number is the simulated
 * WhatsApp number's first sample customer (mos.connectors.simulated.whatsapp). */
const PEOPLE = [
  ["Asha Kulkarni", "asha.kulkarni@example.com", "+919800000101", "hill-stations, pune", "double_opt_in", "Goa family trip form, confirmed by the email link"],
  ["Rohan Deshpande", "rohan.deshpande@example.com", "", "munnar, mumbai", "double_opt_in", "Kerala trip form, confirmed by the email link"],
  ["Meera Joshi", "meera.joshi@example.com", "", "goa-may, pune", "form", "Trip ideas box, website footer"],
  ["Vikram Shah", "vikram.shah@example.com", "", "hill-stations, mumbai", "form", "Trip ideas box, website footer"],
  ["Neha Patil", "neha.patil@example.com", "", "goa-may, pune", "double_opt_in", "Goa family trip form, confirmed by the email link"],
  ["Kabir Mehta", "kabir.mehta@example.com", "", "travel-fair", "manual", "Said yes at the Pune travel fair stall, 14 Dec"],
];
/** Name, where it leads, where it is used, times opened. */
const LINKS = [
  ["Goa family trip (Instagram)", "https://sunriseholidays.example/goa-family-may", "Instagram", 23],
  ["Goa family trip (WhatsApp)", "https://sunriseholidays.example/goa-family-may", "WhatsApp message", 11],
  ["Goa family trip (Google listing)", "https://sunriseholidays.example/goa-family-may", "Somewhere else", 6],
];

/** The app counts a click only when a person's browser opens the link (since #586), and the
 * recorder's own browser says it is an automatic one: these opens come from a phone. */
const PHONE =
  "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36";

/** Opens a link until its page says it was opened `times` times. One open that got no answer
 * (a kept connection the server had just closed) used to be passed over, and the film then
 * waited for "23 clicks" on a page that said 22: the page's own number is what counts. */
async function openLink(ctx, listPage, name, times) {
  const { page } = ctx;
  const address = page.getByLabel(`Address to share for ${name}`);
  let seen = 0;
  for (let round = 0; round < 3 && seen < times; round++) {
    // The address names the site the app is set up to share links on (MOS_PAYMENT_PAGE_URL),
    // which need not be this stack: open the same path here, never on another host.
    const here = new URL(new URL(await address.inputValue()).pathname, ctx.web).toString();
    for (let i = seen; i < times; i++) {
      await page.request
        .get(here, { maxRedirects: 0, headers: { "user-agent": PHONE } })
        .catch((e) => console.warn(`${name}: an open got no answer (${String(e.message).split("\n")[0]})`));
    }
    await page.goto(listPage);
    const row = page.getByRole("listitem").filter({ has: address });
    seen = Number(await row.getByTestId("tracked-link-clicks").innerText());
  }
  if (seen !== times) throw new Error(`${name}: ${seen} opens counted, ${times} wanted`);
}

async function addContact(page, base, [name, email, phone, tags, method, evidence]) {
  await page.goto(`${base}/contacts`);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Add a contact" }).click();
  const add = page.getByRole("dialog", { name: "Add a contact" });
  await add.getByLabel("Email", { exact: true }).fill(email);
  if (phone) await add.getByLabel("Phone (optional)").fill(phone);
  await add.getByLabel("Name (optional)").fill(name);
  await add.getByLabel("Tags (optional)").fill(tags);
  await add.getByLabel("Agreed to marketing email").check();
  await add.getByRole("button", { name: "How they agreed" }).click();
  await add.getByLabel("How they agreed").selectOption(method);
  await add.getByLabel("How we know").fill(evidence);
  await add.getByLabel("Notice they saw").fill(NOTICE);
  await add.getByLabel("Sample contact, for trying the simulated email provider").check();
  await add.getByRole("button", { name: "Add contact" }).click();
  await page.waitForURL(/\/contacts\/[0-9a-f-]+$/);
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;

  for (const person of PEOPLE) await addContact(page, base, person);

  // Asha also ticked WhatsApp updates on the enquiry form (her second yes).
  // Sample contacts have a list of their own (since #581): data=demo shows it.
  await page.goto(`${base}/contacts?q=asha.kulkarni&data=demo`);
  await page.getByRole("link", { name: "Asha Kulkarni" }).click();
  await page.waitForURL(/\/contacts\/[0-9a-f-]+$/);
  await page.getByRole("button", { name: "Record consent" }).click();
  const consent = page.getByRole("dialog", { name: "Record consent" });
  await consent.getByLabel("Channel", { exact: true }).selectOption("whatsapp");
  await consent.getByLabel("They", { exact: true }).selectOption("opted_in");
  await consent.getByLabel("How", { exact: true }).selectOption("form");
  await consent.getByLabel("How we know", { exact: true }).fill("WhatsApp updates box, Goa family trip form");
  await consent.getByLabel("Notice they saw").fill(NOTICE);
  await consent.getByRole("button", { name: "Record" }).click();
  await consent.getByText("Recorded that they agreed.").waitFor();

  // The practice WhatsApp number, and its two customers' messages.
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated WhatsApp" });
  await page.getByLabel("Display name").fill("Sunrise Holidays WhatsApp");
  await page.getByLabel("Account ID").fill("sunrise-holidays-wa");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText('"Sunrise Holidays WhatsApp" connected.').waitFor();
  ctx.py("tests/e2e_whatsapp_messages.py", "read", made.org, made.brand);

  // Three links for one page, one per place it is shared, each opened a few times.
  await page.goto(`${base}/tracked-links`);
  const form = page.getByRole("region", { name: "Make a link" });
  for (const [name, url, where] of LINKS) {
    await form.getByLabel("Name").fill(name);
    await form.getByLabel("Where should it lead?").fill(url);
    await form.getByLabel("Where will you use it?").selectOption({ label: where });
    await form.getByRole("button", { name: "Make link" }).click();
    await page.getByLabel(`Address to share for ${name}`).waitFor();
  }
  for (const [name, , , opened] of LINKS) await openLink(ctx, `${base}/tracked-links`, name, opened);

  await page.goto(`${base}/home`);
  return made;
}
