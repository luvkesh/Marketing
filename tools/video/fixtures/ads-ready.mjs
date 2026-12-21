/**
 * For the ads setup explainer: Sunrise Holidays with an approved Facebook post (written by a
 * marketer, approved by the owner) and a budget of ₹50,000 for the next two months, made by
 * the owner after confirming it's them. No ad account yet: the video connects the practice one.
 */
import { fixture as demoBusiness } from "./demo-business.mjs";
import { fileURLToPath } from "node:url";

import { approvedAdaptation, dayFromNow, marketer, picture, planEntry } from "./lib/studio.mjs";

// The landing page's own example picture of a hill-station sunrise (made for this product).
const HILLS = fileURLToPath(new URL("../../../apps/web/public/landing/plan/travel-ad.webp", import.meta.url));

export async function fixture(ctx) {
  const { page, browser } = ctx;
  const ids = await demoBusiness(ctx);
  const base = `/o/${ids.org}/b/${ids.brand}`;
  await picture(page, "Hill station sunrise", HILLS);
  await planEntry(page, "Monsoon hill stations", "Facebook post", dayFromNow(14));
  const writer = await marketer(browser, page, "riya@sunriseholidays.example");
  await approvedAdaptation(page, writer, {
    idea: "Cool hill towns for the monsoon.",
    headline: "Escape to the hills",
    message: "Hill stations are a short flight away",
    text: "Hill stations are a short flight away, and cool all monsoon.",
    channelText: "Five hill stations within two hours of the city, from 2,499 rupees. Book your monsoon escape today.",
    media: ["Hill station sunrise"],
  });
  await writer.context().close();

  // The budget: making one asks the owner to confirm it's them, then the form is filled again.
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  await page.goto(`${base}/budgets`);
  const make = page.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name").fill("Paid ads");
    await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
    await make.getByLabel("First day").fill(today);
    await make.getByLabel("Last day (optional)").fill(dayFromNow(60));
    await make.getByLabel("Limit", { exact: true }).fill("50000");
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await make.getByRole("link", { name: "Confirm it's you" }).click();
  await page.getByLabel("Authentication code").fill(process.env.MOS_VIDEO_STEP_UP_CODE || "246810");
  await page.getByRole("button", { name: "Confirm" }).click();
  await page.waitForURL(/\/budgets$/);
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await page.getByText("Budget made.", { exact: false }).first().waitFor();
  await page.goto(`${base}/home`);
  return ids;
}
