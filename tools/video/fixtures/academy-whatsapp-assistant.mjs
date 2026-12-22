/**
 * For the Academy lesson on AI permissions (suggest, ask first or act): "Sunrise Holidays"
 * with three family holidays on Products, a Simulated WhatsApp number whose two sample
 * customers wrote in (read as the account's sync would, tests/e2e_whatsapp_messages.py), and
 * the WhatsApp sales assistant turned on by the owner. AI permissions are untouched (Suggest
 * only), so the assistant's card on Comments & messages says "On, drafting only". The
 * messages are read before the assistant is turned on, so no AI runs. Everything is sample
 * data and goes through the app's own screens (FORMAT.md, "Fixtures"). Nothing is sent.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";

/** Code, name, price in rupees (example prices for a family of four), description. */
export const PRODUCTS = [
  ["KER-5D", "Kerala family holiday, 5 days", "40000", "Backwaters, beaches and one houseboat night. Every transfer planned. No hidden costs."],
  ["GOA-4D", "Goa family holiday, 4 days", "32000", "A beach stay near Calangute with breakfast and airport transfers. No hidden costs."],
  ["MUN-3D", "Munnar hill break, 3 days", "24000", "Tea gardens and cool air, with a car and driver for the whole stay. No hidden costs."],
];

/** Adds the products on Products and services. */
export async function products(page, base, list = PRODUCTS) {
  for (const [sku, name, price, description] of list) {
    await page.goto(`${base}/catalog`);
    await page.locator("#sku").fill(sku);
    await page.locator("#name").fill(name);
    await page.locator("#category").fill("Family holidays");
    await page.locator("#price").fill(price);
    await page.locator("#description").fill(description);
    await page.getByRole("button", { name: "Add product" }).click();
    await page.getByText(`${name} added.`).waitFor();
  }
}

/** Connects the practice WhatsApp number and reads its two sample customers' messages. */
export async function whatsappNumber(ctx, base, made) {
  const { page } = ctx;
  await page.goto(`${base}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: "Simulated WhatsApp" });
  await page.getByLabel("Display name").fill("Sunrise Holidays WhatsApp");
  await page.getByLabel("Account ID").fill("sunrise-holidays-wa");
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText('"Sunrise Holidays WhatsApp" connected.').waitFor();
  ctx.py("tests/e2e_whatsapp_messages.py", "read", made.org, made.brand);
}

export async function fixture(ctx) {
  const made = await demoBusiness(ctx);
  const { page } = ctx;
  const base = `/o/${made.org}/b/${made.brand}`;
  await products(page, base);
  await whatsappNumber(ctx, base, made);
  await page.goto(`${base}/community`);
  await page.getByRole("button", { name: "Turn the assistant on" }).click();
  await page.getByTestId("sales-assistant").getByText("On, drafting only", { exact: false }).waitFor();
  await page.goto(`${base}/home`);
  return made;
}
