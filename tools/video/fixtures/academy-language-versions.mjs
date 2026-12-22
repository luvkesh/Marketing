/**
 * For the Academy lesson on adapting a post for another language: "Sunrise Holidays" with
 * its languages (English and Hindi), its brand name among the words never translated, two
 * markets (Pune and Mumbai in rupees, Dubai in dirhams) and one approved Facebook post about
 * Kerala in May, written by the marketer (Priya) and approved by the owner. Priya has written
 * two versions of it, which wait for the owner: a Hindi one that passes every check, and one
 * for Dubai whose price is still in rupees, so its price check fails. Everything goes through
 * the app's own screens (FORMAT.md, "Fixtures").
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { KERALA_PRICE, PROMISE, languages, market, statement } from "./academy-markets.mjs";
import { brandPath, dayFromNow, marketer, planEntry } from "./lib/studio.mjs";

export const WRITER_EMAIL = "priya@sunriseholidays.example";
export const TOPIC = "Kerala in May, with the kids";
const POST =
  "Kerala this May, with no hidden costs. 5 days of backwaters, beaches and one houseboat night, from ₹40,000 for a family of four. Book by 15 April. Sunrise Holidays plans every transfer.";
const HINDI =
  "इस मई केरल चलिए, बिना किसी छिपे ख़र्च के। 5 दिन बैकवॉटर, समंदर और हाउसबोट की एक रात, चार लोगों के परिवार के लिए ₹40,000 से। 15 अप्रैल तक बुक कीजिए। हर ट्रांसफ़र की ज़िम्मेदारी Sunrise Holidays की।";

/**
 * Brief, main version and channel version of the calendar entry, each written by the marketer
 * and approved by the owner, through the Studio as it is today ("Write a brief yourself",
 * then "Write it yourself"). Returns the channel version's address.
 */
async function approvedPost(owner, writer, { idea, headline, message, text }) {
  const base = brandPath(writer);
  await writer.goto(`${base}/studio`);
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  const entries = writer.getByLabel("Calendar entry");
  const wanted = (await entries.locator("option").allTextContents()).find((t) => t.includes(TOPIC));
  if (wanted) await entries.selectOption({ label: wanted });
  else await entries.selectOption({ index: 1 });
  await writer.getByLabel("Key messages (optional)").fill(message);
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  // Any price or promise in the post must come from a statement the brief allows.
  const allowed = writer.locator("input[name=claim_ids]");
  for (let i = 0; i < (await allowed.count()); i++) await allowed.nth(i).check();
  await writer.getByRole("button", { name: "Save brief" }).click();
  await writer.getByText("Brief saved.").waitFor();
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
  if (!(await owner.getByRole("button", { name: "Approve content" }).count())) {
    throw new Error(`the checks refused the post:\n${await owner.getByTestId("qa-panel").innerText()}`);
  }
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
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await writer.getByRole("button", { name: "Send for checks" }).click();
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  const url = writer.url();
  await owner.goto(url);
  await owner.getByRole("button", { name: "Approve channel version" }).click();
  await owner.getByText("Approved for this channel.").waitFor();
  return url;
}

/** The writer saves a version of the approved post on its page ("Write a version"). */
async function writeVersion(writer, target, text) {
  const panel = writer.getByTestId("translations");
  await panel.getByText("Write a version").click();
  await panel.getByLabel("For", { exact: true }).selectOption({ label: target });
  await panel.getByLabel("Text", { exact: true }).fill(text);
  await panel.getByRole("button", { name: "Save version" }).click();
  await panel.getByText("Waiting for review").first().waitFor();
  await writer.reload();
}

export async function fixture(ctx) {
  const { org, brand } = await demoBusiness(ctx);
  const { page, browser } = ctx;
  const base = `/o/${org}/b/${brand}`;
  await languages(page, base, { glossary: "Sunrise Holidays - our name" });
  await market(page, base, { name: "Pune and Mumbai", cities: ["Pune", "Mumbai"] });
  await market(page, base, { country: "United Arab Emirates", name: "Dubai" });

  const writer = await marketer(browser, page, WRITER_EMAIL);
  // The post states the promise and a price: the checks want an approved statement for each.
  await statement(page, writer, base, PROMISE);
  await statement(page, writer, base, KERALA_PRICE);
  await planEntry(page, TOPIC, "Facebook post", dayFromNow(14), { goal: "30 family bookings for May trips" });
  const url = await approvedPost(page, writer, {
    idea: "A Kerala family holiday in May with every cost named up front.",
    headline: "Kerala in May, no hidden costs",
    message: "Five days in Kerala for the family, with no hidden costs",
    text: POST,
  });
  await writer.goto(url);
  await writeVersion(writer, "Hindi (हिन्दी)", HINDI);
  await writeVersion(writer, "Dubai, United Arab Emirates: Hindi (हिन्दी), prices in AED", HINDI);
  await writer.context().close();

  await page.goto(`${base}/home`);
  return { org, brand, post: url };
}
