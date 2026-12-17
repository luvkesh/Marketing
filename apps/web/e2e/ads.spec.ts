import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { onboard } from "./helpers";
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
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const owner = await onboard(browser, `ads-${stamp}@example.test`, "Ads Co", "Main");

  await owner.getByRole("link", { name: "Integrations" }).click();
  await owner.getByLabel("Platform").selectOption({ label: "Simulated Meta Ads" });
  await owner.getByLabel("Display name").fill("Paid social");
  await owner.getByLabel("Account ID").fill(`act-${stamp}`);
  await owner.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(owner.getByText(/"Paid social" connected\./)).toBeVisible();

  // A budget around the campaign, made by the owner with a second factor.
  await owner.getByRole("link", { name: "Budgets" }).click();
  const make = owner.getByRole("region", { name: "Make a budget" });
  const fill = async () => {
    await make.getByLabel("Name").fill("Paid media");
    await make.getByLabel("Limit applies").selectOption({ label: "In total, from the first day to the last" });
    await make.getByLabel("First day").fill(today);
    await make.getByLabel("Last day (optional)").fill(dayFromNow(60));
    await make.getByLabel("Limit", { exact: true }).fill("50000");
  };
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await make.getByRole("link", { name: "Confirm it's you" }).click();
  await owner.getByLabel("Authentication code").fill("246810");
  await owner.getByRole("button", { name: "Confirm" }).click();
  await owner.waitForURL(/\/budgets$/);
  await fill();
  await make.getByRole("button", { name: "Make budget" }).click();
  await expect(owner.getByText("Budget made. Spends in its currency and scope are held against it from now on.")).toBeVisible();

  await planEntry(owner, "Monsoon getaways", "LinkedIn post", dayFromNow(30));
  const writer = await marketer(browser, owner, `ads-writer-${stamp}@example.test`);
  await approvedAdaptation(owner, writer, "Five hill stations within two hours of the city, from 2,499 rupees.");

  // The draft: why launch it, on what data and expecting what.
  await writer.getByRole("link", { name: "Ads", exact: true }).click();
  await expect(writer.getByText("No paid campaigns yet")).toBeVisible();
  const draft = writer.getByRole("region", { name: "Draft a campaign" });
  await draft.getByLabel("Name", { exact: true }).fill("Monsoon hill stations");
  await draft.getByLabel("Hypothesis").fill("Saved hill-station posts bring cheap clicks from Mumbai and Pune.");
  await draft.getByLabel("Amount").fill("2000");
  const first = await draft.getByLabel("First day").inputValue();
  const last = new Date(`${first}T00:00:00Z`);
  last.setUTCDate(last.getUTCDate() + 4);
  await draft.getByLabel("Last day").fill(last.toISOString().slice(0, 10));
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
  expect(ads(writer, "launch", writer.url().split("/").at(-1)!)).toBe("active");
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Active");
  await expect(writer.getByText(/The platform learns until/)).toBeVisible();
  // Its default objective gets no ad group made here, and the page says so.
  await expect(writer.getByRole("region", { name: "Who sees it and what they see" })).toContainText("No ad group was made here");
  const decisions = writer.getByRole("region", { name: "Decisions" }).getByTestId("ad-decision");
  await expect(decisions).toHaveCount(1);
  await expect(decisions.first()).toContainText("Launch");
  await expect(decisions.first()).toContainText("Done");
  await expect(decisions.first()).toContainText("Expected: CPC is at most 12.50 within 7 days");

  // Five days read: the platform still revises the newest, so they are estimates. The
  // platform reports ₹3,000 more for the second day than the campaign could spend.
  expect(ads(writer, "spend", writer.url().split("/").at(-1)!, "5", "300000")).toBe(5);
  await writer.reload();
  const spend = writer.getByRole("region", { name: "Spend" });
  await expect(spend.getByText("demo: simulated platform")).toBeVisible();
  const days = spend.getByTestId("ad-spend-days").locator("tbody tr");
  await expect(days).toHaveCount(5);
  await expect(days.first()).toContainText("confirmed");
  await expect(days.last()).toContainText("estimated");
  await expect(spend.getByTestId("ad-spend-total")).toContainText("of at most ₹12,500.00.");
  const campaignUrl = writer.url();

  // The day past what was reserved alerts once: on the home page, and on the Ads page
  // until someone acknowledges it.
  await writer.getByRole("link", { name: "Home", exact: true }).click();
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
  await writer.getByRole("link", { name: "Home", exact: true }).click();
  await expect(writer.getByText(/past what was reserved/)).toHaveCount(0);
  await writer.goto(campaignUrl);

  // While the platform learns only a pause is offered; it runs and reads back paused.
  const decide = writer.getByRole("region", { name: "Decide" });
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText(["Pause"]);
  await fillDecision(decide, "Clicks cost more than expected in the first days; stop and rethink.", "Goes down by", "100");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", writer.url().split("/").at(-1)!)).toEqual(["executed"]);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Paused");
  await expect(decisions).toHaveCount(2);
  await expect(decisions.last()).toContainText("Pause");
  await expect(decisions.last()).toContainText("Done");
  await expect(decisions.last()).toContainText("Expected: CPC goes down by 100% within 7 days");
  await expect(decide.getByLabel("Decision").locator("option")).toHaveText(["Resume"]);

  // Resumed by a decision, read back active.
  await fillDecision(decide, "The landing page is fixed; run it again.", "Is at most", "12.50");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText("Asked: the platform's campaign is changed and read back next.")).toBeVisible();
  expect(ads(writer, "decide", writer.url().split("/").at(-1)!)).toEqual(["executed"]);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Active");

  // The platform then reports ₹48,000 more for the second day: the spend reaches the
  // ₹50,000 hard budget, which pauses the campaign and keeps it from resuming.
  expect(ads(writer, "spend", writer.url().split("/").at(-1)!, "5", "4800000")).toBe(5);
  await writer.reload();
  await expect(writer.getByTestId("ad-campaign-status")).toHaveText("Paused");
  await expect(writer.getByText(/Paused: the hard budget Paid media is spent until/)).toBeVisible();
  await fillDecision(decide, "Spend looks fine to me; run it again.", "Is at most", "12.50");
  await decide.getByRole("button", { name: "Decide" }).click();
  await expect(decide.getByText(/A hard budget over this campaign is spent for now/)).toBeVisible();

  await writer.getByRole("link", { name: "Home", exact: true }).click();
  const stopped = attention.getByRole("listitem").filter({ hasText: "The hard budget Paid media is spent" });
  await expect(stopped).toContainText(/\(₹[\d,.]+ of ₹50,000\.00\)\. 1 campaign paused: they resume once it is raised\./);
  await stopped.getByRole("link", { name: "Open" }).click();
  const reached = writer.getByRole("region", { name: "Reached by spend" });
  await expect(reached.getByTestId("budget-stops").getByRole("listitem")).toHaveCount(1);
  await expect(reached).toContainText("Campaigns held");
  await expect(reached).toContainText("1 campaign paused.");
  await expect(reached).toContainText(/₹[\d,.]+ reported of ₹50,000\.00/);
});
