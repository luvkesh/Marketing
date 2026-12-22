import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

test("languages and markets: regional languages and a state market", async ({ browser }) => {
  const page = await onboard(browser, `languages-${Date.now()}@example.test`, "Local Co", "Main");
  await openPage(page, "Languages & markets");
  await expect(page.getByRole("heading", { name: "Languages and markets" })).toBeVisible();

  const languages = page.getByRole("complementary");
  await languages.getByLabel("Tamil (தமிழ்)").check();
  await languages.getByLabel("Odia (ଓଡ଼ିଆ)").check();
  await languages.getByLabel("Words never translated").fill("Local Co - our name");
  await languages.getByRole("button", { name: "Save languages" }).click();
  await expect(page.getByText("Languages saved.")).toBeVisible();

  const add = page.locator("form").filter({ has: page.getByRole("button", { name: "Add market" }) });
  await add.getByLabel("Name (optional)").fill("Tamil Nadu");
  const picker = add.getByTestId("place-picker");
  await hydrated(picker);
  await picker.getByLabel("State", { exact: true }).selectOption({ label: "Tamil Nadu" });
  await picker.getByRole("button", { name: "Add place" }).click();
  await picker.getByLabel("Kind of place").selectOption("city");
  await picker.getByLabel("State", { exact: true }).selectOption({ label: "Tamil Nadu" });
  await picker.getByLabel("City", { exact: true }).fill("Chennai");
  await picker.getByRole("button", { name: "Add place" }).click();
  await expect(picker.getByRole("alert")).toHaveText("Chennai, Tamil Nadu is inside Tamil Nadu. Keep one of them.");
  // A new market starts in the main language.
  await expect(add.getByLabel("English", { exact: true })).toBeChecked();
  await add.getByLabel("Tamil (தமிழ்)").check();
  await page.getByRole("button", { name: "Add market" }).click();
  await expect(page.getByText("Market added.")).toBeVisible();
  // The add form starts over, its places too.
  await expect(picker.getByText("No places yet.")).toBeVisible();
  const market = page.getByTestId("markets").getByRole("listitem").filter({ hasText: "Tamil Nadu, India" });
  await expect(market.getByRole("paragraph").filter({ hasText: "Tamil (தமிழ்)" })).toBeVisible();
  await expect(market.getByRole("paragraph").filter({ hasText: /^Tamil Nadu$/ })).toBeVisible();
  await expect(market.getByText("Selling now", { exact: true }).first()).toBeVisible();
});

test("other languages: a Tamil version is checked, written by one person and approved by another", async ({ browser }) => {
  test.setTimeout(240_000);
  const stamp = Date.now();
  const owner = await onboard(browser, `tamil-owner-${stamp}@example.test`, "Tamil Co", "Main");
  await openPage(owner, "Languages & markets");
  const languages = owner.getByRole("complementary");
  await languages.getByLabel("Tamil (தமிழ்)").check();
  await languages.getByRole("button", { name: "Save languages" }).click();
  await expect(owner.getByText("Languages saved.")).toBeVisible();

  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `tamil-writer-${stamp}@example.test`);
  const url = await approvedAdaptation(owner, writer, "Escape to the hills this monsoon in 2 hours.");
  await writer.goto(url);
  const panel = writer.getByTestId("translations");
  await panel.getByText("Write a version").click();
  await expect(panel.getByLabel("For", { exact: true })).toHaveValue("ta-IN|");
  // The AI translator is on, so a writer can also ask it for a first draft.
  await expect(panel.getByLabel("AI draft for")).toHaveValue("ta-IN|");
  // A lost figure fails its check and cannot be approved.
  await panel.getByLabel("Text", { exact: true }).fill("இந்த மழைக்காலத்தில் மலைகளுக்குச் செல்லுங்கள்.");
  await panel.getByRole("button", { name: "Save version" }).click();
  await expect(panel.getByText("Saved, but some checks did not pass.")).toBeVisible();
  await expect(panel.getByText("Numbers and dates unchanged: 2: missing")).toBeVisible();
  await panel.getByLabel("Text", { exact: true }).fill("இந்த மழைக்காலத்தில் 2 மணி நேரத்தில் மலைகளுக்குச் செல்லுங்கள்.");
  await panel.getByRole("button", { name: "Save version" }).click();
  await expect(panel.getByText("Version saved. Someone else approves it.")).toBeVisible();

  await owner.goto(url);
  const review = owner.getByTestId("translations").getByRole("region", { name: "Tamil (தமிழ்)" });
  await expect(review.getByText("Version 2")).toBeVisible();
  await review.getByRole("button", { name: "Approve" }).click();
  await expect(review.getByText("Approved", { exact: true })).toBeVisible();
});
