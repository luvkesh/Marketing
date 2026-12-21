/**
 * For the WhatsApp setup explainer: Sunrise Holidays with an approved WhatsApp broadcast
 * (written by a marketer, approved by the owner). No WhatsApp account yet: the video
 * connects the practice one itself.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./lib/studio.mjs";

export async function fixture(ctx) {
  const { page, browser } = ctx;
  const ids = await demoBusiness(ctx);
  await planEntry(page, "Monsoon getaways", "WhatsApp broadcast", dayFromNow(14));
  const writer = await marketer(browser, page, "riya@sunriseholidays.example");
  await approvedAdaptation(page, writer, {
    idea: "Cool hill towns for the monsoon.",
    headline: "Escape to the hills",
    message: "Hill stations are a short flight away",
    text: "Hill stations are a short flight away, and cool all monsoon.",
    channelText: "Five hill stations within two hours of the city, from 2,499 rupees. Reply YES for the list.",
  });
  await writer.context().close();
  await page.goto(`/o/${ids.org}/b/${ids.brand}/home`);
  return ids;
}
