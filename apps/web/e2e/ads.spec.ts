import { execFileSync } from "node:child_process";
import path from "node:path";

import { type Browser, expect, test, type Page } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";
import { approvedAdaptation, dayFromNow, marketer, planEntry } from "./studio-helpers";

/**
 * Browser tests run no worker, so nothing reaches the ad platform from here: the helper
 * (apps/api/tests/e2e_ads.py) runs a launch or a decision on the simulated platform as the
 * workflows would, or reads the campaign's spend with the platform's clock moved ahead.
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

/** An organization with a simulated Meta ad account and a ₹50,000 budget around it. */
async function adsOrg(browser: Browser, stamp: number, name: string): Promise<Page> {
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const owner = await onboard(browser, `${name}-${stamp}@example.test`, "Ads Co", "Main");

  await openPage(owner, "Connected accounts");
  await owner.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await owner.getByLabel("Display name").fill("Paid social");
  await owner.getByLabel("Account ID").fill(`act-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Paid social" connected\./)).toBeVisible();

  // A budget around the campaign, made by the owner with a second factor.
  await openPage(owner, "Budgets");
  const make = owner.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name", { exact: true }).fill("Paid media");
    await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
    await make.getByLabel("First day").fill(today);
    await make.getByLabel("Last day (optional)").fill(dayFromNow(60));
    await make.getByLabel("Limit", { exact: true }).fill("50000");
  };
  await fill();
  // Make budget goes straight on to the second factor, and makes it on the way back.
  await make.getByRole("button", { name: "Make budget" }).click();
  await owner.getByLabel("Authentication code").fill("246810");
  await owner.getByRole("button", { name: "Confirm" }).click();
  await owner.waitForURL(/\/budgets$/);
  await expect(owner.getByText("Budget made. Spends in its currency and scope are held against it from now on.")).toBeVisible();

  return owner;
}

/** The draft form, filled for a campaign of ``days`` days from its first day. */
async function draftCampaign(page: Page, name: string, days: number): Promise<void> {
  const draft = page.getByRole("region", { name: "Draft a campaign" });
  await draft.getByLabel("Name", { exact: true }).fill(name);
  await draft.getByLabel("The idea behind it").fill("Saved hill-station posts bring cheap clicks from Mumbai and Pune.");
  await draft.getByLabel("Amount").fill("2000");
  const first = await draft.getByLabel("First day").inputValue();
  const last = new Date(`${first}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() + days);
  await draft.getByLabel("Last day").fill(last.toISOString().slice(0, 10));
}

async function fillDecision(scope: ReturnType<Page["getByRole"]>, why: string, direction: string, by: string): Promise<void> {
  await scope.getByLabel("Why").fill(why);
  await scope.getByLabel("Expected: it").selectOption({ label: direction });
  await scope.getByLabel("Expected: by or to").fill(by);
}

test("ads: a campaign is drafted from approved creative, launched within a budget, shows its spend by day, alerts once on a day past what was reserved, is paused and resumed by decisions and is stopped by the hard budget its spend reaches", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const stamp = Date.now();
  const owner = await adsOrg(browser, stamp, "ads");

  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `ads-writer-${stamp}@example.test`);
  await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city.");

  // The draft: why launch it, on what data and expecting what.
  await openPage(writer, "Ads");
  await expect(writer.getByText("No paid campaigns yet")).toBeVisible();
  const draft = writer.getByRole("region", { name: "Draft a campaign" });
  await draftCampaign(writer, "Monsoon hill stations", 4);
  // The aim comes from the platform's own list, in plain words; this one gets no ad made here.
  await draft.getByLabel("What the ads should achieve").selectOption({ label: "Sales and bookings" });
  await expect(draft.getByTestId("made-here")).toHaveText("This app makes the campaign only; you add its ads on the platform.");
  await expect(draft.getByTestId("no-preview")).toBeVisible();
  await expect(draft.getByLabel("Number that judges it")).toHaveValue("cpc");
  await fillDecision(draft, "Hill-station posts drew the most saves this month; test them as ads.", "Is at most", "12.50");
  await draft.getByRole("button", { name: "Draft campaign" }).click();
  await writer.waitForURL(/\/ads\/[0-9a-f-]+$/);
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Draft");
  await expect(writer.getByTestId("ad-campaign-budget")).toHaveText("₹2,000.00 a day");
  await expect(writer.getByText("₹12,500.00 by the platform's rules")).toBeVisible();
  const checks = writer.getByTestId("ad-checks").getByRole("listitem");
  await expect(checks.first()).toBeVisible();
  await expect(checks.filter({ hasText: "Fails" })).toHaveCount(0);
  await expect(writer.getByRole("region", { name: "Spend" })).toContainText("Nothing is spent before it launches.");

  // Launch: the gateway holds the most it can cost, then the platform makes it.
  await writer.getByRole("button", { name: "Launch campaign" }).click();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Launching");
  await expect(writer.getByText("Queued: it is made on the platform next.")).toBeVisible();
  expect(ads(writer, "launch", new URL(writer.url()).pathname.split("/").at(-1)!)).toBe("active");
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Active");
  // Five days, shorter than the platform settles in: it settles in to its last day.
  await expect(writer.getByText(/Settling in to its last day/)).toBeVisible();
  // Its default objective gets no ad group made here, and the page says so.
  await expect(writer.getByRole("region", { name: "Who sees it and what they see" })).toContainText("No ad group was made here");
  const decisions = writer.getByRole("region", { name: "Decisions" }).getByTestId("ad-decision");
  await expect(decisions).toHaveCount(1);
  await expect(decisions.first()).toContainText("Launch");
  await expect(decisions.first()).toContainText("Done");
  await expect(decisions.first()).toContainText("Expected: Cost per click is at most ₹12.50 within 7 days");

  // Five days read: the platform still revises the newest, so they are estimates. The
  // platform reports ₹3,000 more for the second day than the campaign could spend.
  expect(ads(writer, "spend", new URL(writer.url()).pathname.split("/").at(-1)!, "5", "300000")).toBe(5);
  await writer.reload();
  const spend = writer.getByRole("region", { name: "Spend" });
  await expect(spend.getByText("Demo data: simulated ad platform")).toBeVisible();
  // The day-by-day table waits behind one click.
  await spend.getByRole("button", { name: "Show spend by day" }).click();
  const days = spend.getByTestId("ad-spend-days").locator("tbody tr");
  await expect(days).toHaveCount(5);
  await expect(days.first()).toContainText("Final");
  await expect(days.last()).toContainText("Estimate");
  await expect(spend.getByTestId("ad-spend-total")).toContainText("of at most ₹12,500.00.");
  const campaignUrl = writer.url();

  // The day past what was reserved alerts once: on the home page, and on the Ads page
  // until someone acknowledges it.
  await openPage(writer, "Home");
  const attention = writer.getByRole("region", { name: "Needs attention" });
  const overspend = attention.getByRole("listitem").filter({ hasText: "past what was reserved" });
  await expect(overspend).toContainText(/Paid social \(Simulated Meta Ads\) spent ₹[\d,.]+ past what was reserved/);
  await overspend.getByRole("link", { name: "Open" }).click();
  const spendChecks = writer.getByRole("region", { name: "Spend checks" });
  const alerted = spendChecks.getByTestId("spend-alerts").getByRole("listitem").filter({ hasText: "Overspent" });
  await expect(alerted).toHaveCount(1);
  await expect(alerted).toContainText(/₹[\d,.]+ reported, ₹2,500.00 allowed: ₹[\d,.]+ over/);
  await alerted.getByLabel("What you found or did").fill("Meta billed the day twice; support case opened.");
  await alerted.getByRole("button", { name: "Acknowledge" }).click();
  await expect(spendChecks.getByText("Acknowledged: Meta billed the day twice; support case opened.")).toBeVisible();
  await openPage(writer, "Home");
  await expect(writer.getByText(/past what was reserved/)).toHaveCount(0);
  await writer.goto(campaignUrl);

  // While the platform learns only a pause is offered; it runs and reads back paused.
  const decide = writer.getByRole("region", { name: "Decide" });
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText(["Pause"]);
  await fillDecision(decide, "Clicks cost more than expected in the first days; stop and rethink.", "Goes down by", "100");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", new URL(writer.url()).pathname.split("/").at(-1)!)).toEqual(["executed"]);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Paused");
  await expect(decisions).toHaveCount(2);
  await expect(decisions.last()).toContainText("Pause");
  await expect(decisions.last()).toContainText("Done");
  await expect(decisions.last()).toContainText("Expected: Cost per click goes down by 100% within 7 days");
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText(["Resume"]);

  // Resumed by a decision, read back active.
  await fillDecision(decide, "The landing page is fixed; run it again.", "Is at most", "12.50");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", new URL(writer.url()).pathname.split("/").at(-1)!)).toEqual(["executed"]);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Active");

  // The platform then reports ₹48,000 more for the second day: the spend reaches the
  // ₹50,000 hard budget, which pauses the campaign and keeps it from resuming.
  expect(ads(writer, "spend", new URL(writer.url()).pathname.split("/").at(-1)!, "5", "4800000")).toBe(5);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Paused");
  await expect(writer.getByText(/Paused: the hard budget Paid media is spent until/)).toBeVisible();
  await fillDecision(decide, "Spend looks fine to me; run it again.", "Is at most", "12.50");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText(/A hard budget over this campaign is spent for now/)).toBeVisible();

  await openPage(writer, "Home");
  const stopped = attention.getByRole("listitem").filter({ hasText: "The hard budget Paid media is spent" });
  await expect(stopped).toContainText(/\(₹[\d,.]+ of ₹50,000\.00\)\. 1 campaign paused\. They stay paused until you raise the budget and then resume each one\./);
  await stopped.getByRole("link", { name: "Open" }).click();
  const reached = writer.getByRole("region", { name: "Reached by spend" });
  await expect(reached.getByTestId("budget-stops").getByRole("listitem")).toHaveCount(1);
  await expect(reached).toContainText("Campaigns held");
  await expect(reached).toContainText("1 campaign paused.");
  await expect(reached).toContainText(/₹[\d,.]+ reported of ₹50,000\.00/);
});

test("ads: a traffic campaign shows its ad group, whom it reaches and its ad with the creative, and changes the creative and who sees it by decisions once the platform has learned", async ({
  browser,
}) => {
  test.setTimeout(300_000);
  const stamp = Date.now();
  const owner = await adsOrg(browser, stamp, "adsets");

  // A stored image with a licence, shown by two approved creatives.
  await openPage(owner, "Media library");
  await owner.getByLabel("Title", { exact: true }).first().fill("Hill station");
  await owner.getByLabel("Image", { exact: true }).setInputFiles({ name: "hills.png", mimeType: "image/png", buffer: PIXEL });
  await owner.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(owner.getByText("Uploaded and checked.")).toBeVisible({ timeout: 30_000 });
  await owner.getByTestId("asset").filter({ hasText: "Hill station" }).getByRole("link", { name: "Hill station" }).click();
  await owner.getByText("Record the right to use").click();
  await owner.getByRole("button", { name: "Save right to use" }).click();
  await expect(owner.getByText("Right to use saved.")).toBeVisible();

  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `adsets-writer-${stamp}@example.test`);
  await approvedAdaptation(owner, writer, "Toy trains to the hills, all year round.", ["Hill station"]);
  await openPage(owner, "Calendar");
  const plan = owner.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill("Misty mornings");
  await plan.getByLabel("Day").fill(dayFromNow(31));
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: "LinkedIn post" });
  await plan.getByLabel("Goal it serves").selectOption({ label: "Revenue growth" });
  await plan.getByLabel("Number that shows if it worked").selectOption({ label: "Sales for each unit spent on ads" });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await expect(plan.getByText('"Misty mornings" planned.')).toBeVisible();
  await approvedAdaptation(owner, writer, "Misty mornings two hours away, all monsoon long.", ["Hill station"]);

  // A traffic campaign gets an ad group and an ad from the creative, linking to the site.
  await openPage(writer, "Ads");
  const draft = writer.getByRole("region", { name: "Draft a campaign" });
  await draftCampaign(writer, "Toy trains", 10);
  await draft.getByLabel("Ad content").selectOption({ label: "LinkedIn post: Toy trains to the hills, all year round." });
  // Visits to the website is the first aim offered, as it makes an ad from the post; the
  // preview shows the post's words and picture, and what is still missing.
  await expect(draft.getByLabel("What the ads should achieve")).toHaveValue("OUTCOME_TRAFFIC");
  await expect(draft.getByLabel("What the ads should achieve").locator("option:checked")).toHaveText("Visits to your website");
  const preview = draft.getByTestId("ad-preview");
  await expect(preview.getByTestId("ad-preview-text")).toHaveText("Toy trains to the hills, all year round.");
  await expect(preview.getByRole("img", { name: "The ad's picture" })).toBeVisible();
  await expect(preview.getByTestId("ad-gaps")).toContainText("Add where the ad links to");
  // Awareness is judged by cost per 1,000 views until a number is picked by hand.
  await draft.getByLabel("What the ads should achieve").selectOption({ label: "Be seen by more people" });
  await expect(draft.getByLabel("Number that judges it")).toHaveValue("cpm");
  await draft.getByLabel("What the ads should achieve").selectOption({ label: "Visits to your website" });
  await expect(draft.getByLabel("Number that judges it")).toHaveValue("cpc");
  await expect(draft.getByLabel("Expected: number")).toHaveValue("cpc");
  await draft.getByLabel("Where the ad links to").fill("https://example.com/hills");
  await expect(preview.getByTestId("ad-preview-host")).toHaveText("example.com");
  await expect(preview.getByTestId("ad-ready")).toBeVisible();
  await draft.getByText("Who sees the ads").click();
  // Places and languages are picked by name: all of India and English to start with.
  await expect(draft.getByTestId("place-picker").getByText("India", { exact: true })).toBeVisible();
  await expect(draft.getByLabel("English", { exact: true })).toBeChecked();
  await fillDecision(draft, "Toy-train posts drew the most saves this month; test them as ads.", "Is at most", "12.50");
  await draft.getByRole("button", { name: "Draft campaign" }).click();
  await writer.waitForURL(/\/ads\/[0-9a-f-]+$/);
  // The draft shows the ad as it may look, from the same post.
  const looks = writer.getByRole("region", { name: "How the ad may look" });
  await expect(looks.getByTestId("ad-preview-text")).toHaveText("Toy trains to the hills, all year round.");
  await expect(looks.getByTestId("ad-preview-host")).toHaveText("example.com");
  await expect(writer.getByTestId("ad-checks").getByRole("listitem").filter({ hasText: "Fails" })).toHaveCount(0);
  await writer.getByRole("button", { name: "Launch campaign" }).click();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Launching");
  const id = new URL(writer.url()).pathname.split("/").at(-1)!;
  expect(ads(writer, "launch", id)).toBe("active");
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Active");

  const seen = writer.getByRole("region", { name: "Who sees it and what they see" });
  const group = seen.getByTestId("ad-group");
  await expect(group).toHaveCount(1);
  await expect(group.getByText("Ad group 1")).toHaveAttribute("title", "Meta calls this an ad set.");
  await expect(group.getByTestId("ad-group-status")).toHaveText("On");
  await expect(group.getByTestId("ad-group-audience")).toHaveText("In India · ages 18 to 65+ · everyone · speaking English");
  const adRows = group.getByTestId("ad");
  await expect(adRows).toHaveCount(1);
  await expect(adRows.first().getByTestId("ad-status")).toHaveText("On");
  await expect(adRows.first().getByRole("link", { name: /Toy trains to the hills/ })).toBeVisible();
  await expect(adRows.first().getByRole("img", { name: "The ad's image 1" })).toBeVisible();
  await expect(adRows.first()).toContainText("1 image uploaded");

  // While the platform learns, neither is offered, and the page says when they are.
  const decide = writer.getByRole("region", { name: "Decide" });
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText(["Pause"]);
  await expect(decide.getByTestId("ad-decide-note")).toContainText("once the platform has learned");

  // Once it has learned: a new ad shows the other creative and the old one is paused.
  ads(writer, "learned", id);
  await writer.reload();
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText([
    "Pause",
    "Budget change",
    "Change the creative",
    "Change who sees it",
  ]);
  await decide.getByLabel("Decision").selectOption({ label: "Change the creative" });
  await decide.getByLabel("New creative for the ad").selectOption({ label: "LinkedIn post: Misty mornings two hours away, all monsoon long." });
  await fillDecision(decide, "The toy-train ad's clicks cost too much; try the misty mornings.", "Is at most", "10");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", id)).toEqual(["executed"]);
  await writer.reload();
  await expect(adRows).toHaveCount(2);
  await expect(adRows.first().getByTestId("ad-status")).toHaveText("Paused");
  await expect(adRows.first()).toContainText("replaced by a newer ad");
  await expect(adRows.last().getByTestId("ad-status")).toHaveText("On");
  await expect(adRows.last().getByRole("link", { name: /Misty mornings two hours away/ })).toBeVisible();
  const decisions = writer.getByRole("region", { name: "Decisions" }).getByTestId("ad-decision");
  await expect(decisions.last()).toContainText("Change the creative");
  await expect(decisions.last()).toContainText("Done");
  await expect(decisions.last().getByTestId("ad-decision-change")).toHaveText(
    "A new ad shows LinkedIn post: Misty mornings two hours away, all monsoon long. (was LinkedIn post: Toy trains to the hills, all year round.)",
  );
  await expect(decisions.last()).toContainText("Expected: Cost per click is at most ₹10 within 7 days");

  // Who sees it: women 25 to 44 in Kerala and the UAE, picked by name.
  await decide.getByLabel("Decision").selectOption({ label: "Change who sees it" });
  const who = decide.getByRole("group", { name: "Who sees it (only to change who sees it)" });
  const places = who.getByTestId("place-picker");
  await hydrated(places);
  await places.getByLabel("State", { exact: true }).selectOption({ label: "Kerala" });
  await places.getByRole("button", { name: "Add place" }).click();
  await expect(places.getByRole("alert")).toHaveText("Kerala is inside India. Keep one of them.");
  await places.getByRole("button", { name: "Remove India" }).click();
  await places.getByRole("button", { name: "Add place" }).click();
  await places.getByLabel("Kind of place").selectOption("country");
  await places.getByLabel("Country", { exact: true }).selectOption({ label: "United Arab Emirates" });
  await places.getByRole("button", { name: "Add place" }).click();
  await who.getByLabel("Youngest").fill("25");
  await who.getByLabel("Oldest").fill("44");
  await who.getByLabel("Who", { exact: true }).selectOption({ label: "Women" });
  await fillDecision(decide, "Women 25 to 44 in Kerala saved most of the posts; reach them, in the UAE too.", "Is at most", "10");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", id)).toEqual(["executed"]);
  await writer.reload();
  // As the platform reads it back (its own order).
  await expect(group.getByTestId("ad-group-audience")).toHaveText(
    "In United Arab Emirates, Kerala · ages 25 to 44 · women · speaking English",
  );
  await expect(decisions.last()).toContainText("Change who sees it");
  await expect(decisions.last()).toContainText("Done");
  await expect(decisions.last().getByTestId("ad-decision-change")).toHaveText(
    "Now reaches In United Arab Emirates, Kerala · ages 25 to 44 · women · speaking English (was In India · ages 18 to 65+ · everyone · speaking English)",
  );
});
