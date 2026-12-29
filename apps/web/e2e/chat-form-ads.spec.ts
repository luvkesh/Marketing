import { execFileSync } from "node:child_process";
import path from "node:path";

import { type Browser, expect, test, type Page } from "@playwright/test";

import { onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/**
 * Chat-Click Ads and Form Funnel: a form ad is set up from its tiles and fields, launched on
 * the practice Meta account by the helper (apps/api/tests/e2e_ads.py, as the workflow would),
 * and its campaign page shows the people its form brought once the platform's leads are read.
 * Nothing reaches a real platform; no money is spent. Screenshots (desktop and phone) go to
 * test-results for a person to look at.
 */
function ads(page: Page, ...args: string[]): unknown {
  const match = /\/o\/([^/]+)\/b\/([^/]+)\//.exec(new URL(page.url()).pathname);
  if (!match) throw new Error(`not on a brand page: ${page.url()}`);
  const out = execFileSync("uv", ["run", "python", "-m", "tests.e2e_ads", args[0]!, match[1]!, ...args.slice(1)], {
    cwd: path.join(__dirname, "..", "..", "api"),
    encoding: "utf8",
  });
  return JSON.parse(out.trim().split("\n").at(-1)!);
}

const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

async function formAdsOrg(browser: Browser, stamp: number): Promise<Page> {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const owner = await onboard(browser, `forms-${stamp}@example.test`, "Form Co", "Main");
  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await owner.getByLabel("Display name").fill("Paid social");
  await owner.getByLabel("Account ID").fill(`act-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Paid social" connected\./)).toBeVisible();

  await openPage(owner, "Budgets");
  const make = owner.getByRole("region", { name: "Make a budget" });
  await make.getByLabel("Name", { exact: true }).fill("Paid media");
  await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
  await make.getByLabel("First day").fill(today);
  await make.getByLabel("Last day (optional)").fill(dayFromNow(60));
  await make.getByLabel("Limit", { exact: true }).fill("50000");
  await make.getByRole("button", { name: "Make budget" }).click();
  await owner.getByLabel("Authentication code").fill("246810");
  await owner.getByRole("button", { name: "Confirm" }).click();
  await owner.waitForURL(/\/budgets$/);

  await openPage(owner, "Media library");
  await owner.getByLabel("Title", { exact: true }).first().fill("Hill station");
  await owner.getByLabel("Image", { exact: true }).setInputFiles({ name: "hills.png", mimeType: "image/png", buffer: PIXEL });
  await owner.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(owner.getByText("Uploaded and checked.")).toBeVisible({ timeout: 30_000 });
  await owner.getByTestId("asset").filter({ hasText: "Hill station" }).getByRole("link", { name: "Hill station" }).click();
  await owner.getByText("Record the right to use").click();
  await owner.getByRole("button", { name: "Save right to use" }).click();
  await expect(owner.getByText("Right to use saved.")).toBeVisible();
  return owner;
}

test("chat and form ads: a form ad is set up from its tiles, launched, and its page shows the people its form brought", async ({
  browser,
}) => {
  test.setTimeout(300_000);
  const stamp = Date.now();
  const owner = await formAdsOrg(browser, stamp);
  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `forms-writer-${stamp}@example.test`);
  await approvedAdaptation(owner, writer, "Toy trains to the hills, all year round.", ["Hill station"]);

  await openPage(writer, "Ads");
  const draft = writer.getByRole("region", { name: "Draft a campaign" });
  await draft.getByLabel("Name", { exact: true }).fill("Hill leads");
  await draft.getByLabel("The idea behind it").fill("People who saved hill-station posts will ask for a quote.");
  await draft.getByLabel("Amount").fill("2000");
  const first = await draft.getByLabel("First day").inputValue();
  const last = new Date(`${first}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() + 10);
  await draft.getByLabel("Last day").fill(last.toISOString().slice(0, 10));
  await draft.getByLabel("Ad content").selectOption({ label: "LinkedIn post: Toy trains to the hills, all year round." });

  // Three tiles; WhatsApp waits for a connected number, the form sets the aim to leads.
  const where = draft.getByRole("radiogroup", { name: "Where the ad takes people" });
  await expect(where).toBeVisible();
  await writer.setViewportSize({ width: 1280, height: 900 });
  await where.scrollIntoViewIfNeeded();
  await writer.screenshot({ path: "test-results/chat-form-ads/setup-desktop.png", fullPage: false });
  await where.getByText("A form in the ad").click();
  await expect(draft.getByLabel("What the ads should achieve")).toHaveValue("OUTCOME_LEADS");
  await expect(draft.getByLabel("Number that judges it")).toHaveValue("cpl");
  const fields = draft.getByTestId("form-fields");
  await draft.getByLabel("Your question 1").fill("When do you want to travel?");
  await draft.getByLabel("Your privacy policy").fill("https://example.com/privacy");
  await draft.getByLabel("After they send it").fill("Thanks! We will call you today.");
  await draft.getByLabel("Ask to send offers (optional)").fill("Send me offers on WhatsApp");
  await expect(draft.getByLabel("Offers go by")).toHaveValue("whatsapp");
  await fields.scrollIntoViewIfNeeded();
  await writer.screenshot({ path: "test-results/chat-form-ads/form-fields-desktop.png", fullPage: false });
  await writer.setViewportSize({ width: 390, height: 844 });
  await where.scrollIntoViewIfNeeded();
  await writer.screenshot({ path: "test-results/chat-form-ads/setup-phone.png", fullPage: false });
  await fields.scrollIntoViewIfNeeded();
  await writer.screenshot({ path: "test-results/chat-form-ads/form-fields-phone.png", fullPage: false });
  await writer.setViewportSize({ width: 1280, height: 900 });

  await draft.getByLabel("Why").fill("Saved posts suggest people want to ask about prices.");
  await draft.getByLabel("Expected: it").selectOption({ label: "Is at most" });
  await draft.getByLabel("Expected: by or to").fill("150");
  await draft.getByRole("button", { name: "Draft campaign" }).click();
  await writer.waitForURL(/\/ads\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("ad-preview").getByTestId("ad-preview-action")).toHaveText("Sign up");
  await expect(writer.getByRole("region", { name: "People who sent the form" })).toHaveCount(0);
  await writer.getByRole("button", { name: "Launch campaign" }).click();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Launching");
  const id = new URL(writer.url()).pathname.split("/").at(-1)!;
  expect(ads(writer, "launch", id)).toBe("active");

  // Launched: the card says nobody yet until the platform's leads are read.
  await writer.reload();
  const people = writer.getByRole("region", { name: "People who sent the form" });
  await expect(people.getByText("Nobody yet")).toBeVisible();
  const shown = ads(writer, "leads", id, "12") as number;
  expect(shown).toBeGreaterThan(0);
  await writer.reload();
  await expect(people.getByTestId("ad-people-total")).not.toHaveText("0");
  await expect(people.getByTestId("ad-people-list").getByRole("listitem").first()).toContainText("Sent the form");
  await people.scrollIntoViewIfNeeded();
  await people.screenshot({ path: "test-results/chat-form-ads/people-desktop.png" });
  await writer.setViewportSize({ width: 390, height: 844 });
  await people.scrollIntoViewIfNeeded();
  await people.screenshot({ path: "test-results/chat-form-ads/people-phone.png" });

  // A person opens their contact from the card.
  await people.getByTestId("ad-people-list").getByRole("link").first().click();
  await writer.waitForURL(/\/contacts\/[0-9a-f-]+$/);
});
