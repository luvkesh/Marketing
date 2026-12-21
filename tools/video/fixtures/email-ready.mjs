/**
 * For the email setup explainer: Sunrise Holidays with an approved newsletter (written by a
 * marketer, approved by the owner) and two practice contacts who agreed to marketing email.
 * No email provider yet: the video connects the practice one, and adds a third contact.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./lib/studio.mjs";

async function contact(page, base, email) {
  await page.goto(`${base}/contacts`);
  await page.waitForLoadState("networkidle");
  await page.getByRole("button", { name: "Add a contact" }).click();
  const add = page.getByRole("dialog", { name: "Add a contact" });
  await add.getByLabel("Email", { exact: true }).fill(email);
  await add.getByLabel("Agreed to marketing email").check();
  await add.getByRole("button", { name: "How they agreed" }).click();
  await add.getByLabel("How we know").fill("Newsletter box on the website");
  await add.getByLabel("Notice they saw").fill("2026-12");
  await add.getByLabel("Sample contact, for trying the simulated email provider").check();
  await add.getByRole("button", { name: "Add contact" }).click();
  await page.waitForURL(/\/contacts\/[0-9a-f-]+$/);
}

export async function fixture(ctx) {
  const { page, browser } = ctx;
  const ids = await demoBusiness(ctx);
  const base = `/o/${ids.org}/b/${ids.brand}`;
  await contact(page, base, "asha@example.com");
  await contact(page, base, "ravi@example.com");
  await planEntry(page, "Monsoon newsletter", "Email newsletter", dayFromNow(14));
  const writer = await marketer(browser, page, "riya@sunriseholidays.example");
  await approvedAdaptation(page, writer, {
    idea: "Cool hill towns for the monsoon.",
    headline: "Escape to the hills",
    message: "Hill stations are a short flight away",
    text: "Hill stations are a short flight away, and cool all monsoon.",
    channelText: "Five hill stations within two hours of the city, from 2,499 rupees. Pick yours and book this week.",
  });
  await writer.context().close();
  await page.goto(`${base}/home`);
  return ids;
}
