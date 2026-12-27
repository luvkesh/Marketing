import { describe, expect, it } from "vitest";

import {
  type Budget,
  budgetMessage,
  budgetProblem,
  channelOptions,
  countedLine,
  demoCountedMinor,
  replacedShown,
  demoLine,
  spentCell,
  otherBrands,
  knownTimeZone,
  timeZoneOptions,
  dayBefore,
  leftLine,
  loosens,
  periodLabel,
  readBudgetForm,
  reachedLine,
  readChangeForm,
  scopeLabel,
  stoppedLine,
  spentLine,
  usedLine,
  usedPercent,
  windowLabel,
} from "@/lib/budgets";
import { problemState } from "@/lib/form";

const BRAND = "0193f0c2-0000-7000-8000-000000000001";

function form(values: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(values)) f.set(k, v);
  return f;
}

const NEW = {
  name: "Paid media",
  where: "brand",
  period: "month",
  starts_on: "2027-01-01",
  currency: "inr",
  limit: "5,00,000.50",
  time_zone: "Asia/Kolkata",
  hard: "hard",
};

describe("budgets", () => {
  it("names windows by their first and last day", () => {
    expect(dayBefore("2027-03-01")).toBe("2027-02-28");
    expect(dayBefore("2028-03-01")).toBe("2028-02-29");
    expect(windowLabel({ start: "2027-01-01", end: "2027-02-01" })).toBe("1 Jan 2027 to 31 Jan 2027");
    expect(windowLabel({ start: "2027-01-05", end: "2027-01-06" })).toBe("5 Jan 2027");
  });

  it("names a budget's period and scope", () => {
    expect(periodLabel({ period: "month", starts_on: "2027-01-01", ends_on: null })).toBe("Each month from 1 Jan 2027");
    expect(periodLabel({ period: "total", starts_on: "2027-01-01", ends_on: "2027-03-31" })).toBe(
      "In total from 1 Jan 2027 to 31 Mar 2027",
    );
    const names = (id: string) => (id === BRAND ? "Main" : undefined);
    expect(scopeLabel({ brand_id: null, channel: null, campaign_id: null }, names)).toBe("Whole organization");
    expect(scopeLabel({ brand_id: BRAND, channel: "meta_ads", campaign_id: "c" }, names, () => "Diwali")).toBe(
      "Brand Main, Meta Ads channel, campaign Diwali",
    );
  });

  it("writes out what is used and left, and how far past the limit", () => {
    const w = {
      start: "2027-01-01",
      end: "2027-02-01",
      limit_minor: 500_000,
      held_minor: 20_000,
      committed_minor: 30_000,
      estimated_minor: 0,
      confirmed_minor: 0,
      used_minor: 50_000,
      remaining_minor: 450_000,
    };
    expect(usedLine(w, "INR")).toBe("₹500.00 used of ₹5,000.00");
    expect(leftLine(w, "INR")).toBe("₹4,500.00 left");
    expect(usedPercent(w)).toBe(10);
    const over = { ...w, used_minor: 560_000, remaining_minor: -60_000 };
    expect(leftLine(over, "INR")).toBe("₹600.00 over the limit");
    expect(usedPercent(over)).toBe(100);
    // tester-c #5: ₹40,737.96 of ₹60,000 is 67.9%, shown as "67% used" by the API.
    expect(usedPercent({ ...w, limit_minor: 6_000_000, used_minor: 4_073_796 })).toBe(67);
    expect(usedPercent({ ...w, limit_minor: 100_000, used_minor: 79_600 })).toBe(79);
  });

  it("says no spend was reported for a period, not ₹0.00 spent", () => {
    // tester-c #8: weeks before the first read showed "₹0.00" as if measured.
    expect(spentCell({ estimated_minor: 0, confirmed_minor: 0 }, "INR")).toBe("None reported");
    expect(spentCell({ estimated_minor: 1_000, confirmed_minor: 500 }, "INR")).toBe("₹15.00");
    expect(spentCell({ estimated_minor: 0, confirmed_minor: 0 }, "INR", "whatsapp")).toBe("In Used");
  });

  it("writes out what the platforms report was spent", () => {
    expect(spentLine({ estimated_minor: 0, confirmed_minor: 0 }, "INR")).toBe("No spend reported");
    expect(spentLine({ estimated_minor: 0, confirmed_minor: 0 }, "INR", "whatsapp")).toBe(
      "WhatsApp message charges are in what is used, settling to what Meta charged",
    );
    expect(spentLine({ estimated_minor: 0, confirmed_minor: 100_000 }, "INR")).toBe("₹1,000.00 spent, all confirmed");
    expect(spentLine({ estimated_minor: 35_000, confirmed_minor: 0 }, "INR")).toBe("₹350.00 spent, not yet confirmed");
    expect(spentLine({ estimated_minor: 250_000, confirmed_minor: 100_000 }, "INR")).toBe(
      "₹3,500.00 spent, ₹1,000.00 of it confirmed",
    );
  });

  it("says why a campaign counts what it does", () => {
    const c = {
      campaign_ref: "c-1",
      waiting_launch: false,
      brand_id: null,
      channel: "meta_ads",
      integration_account_id: null,
      reserved_minor: 300_000,
      estimated_minor: 200_000,
      confirmed_minor: 0,
      counted_minor: 300_000,
      days: 1,
      last_read_at: null,
    };
    expect(countedLine(c, "INR")).toBe("₹3,000.00 set aside counts until it spends more");
    expect(countedLine({ ...c, estimated_minor: 350_000, counted_minor: 350_000 }, "INR")).toBe(
      "Spent ₹3,500.00, more than the ₹3,000.00 set aside: what it spent counts",
    );
    expect(countedLine({ ...c, reserved_minor: 0, counted_minor: 200_000 }, "INR")).toBe(
      "Nothing set aside for it: all ₹2,000.00 it spent counts",
    );
  });

  it("says a launch waiting for approval holds its money", () => {
    const c = {
      campaign_ref: null,
      waiting_launch: true,
      ad_campaign_id: "a-1",
      brand_id: "b-1",
      channel: "google_ads",
      integration_account_id: "demo",
      reserved_minor: 600_000,
      estimated_minor: 0,
      confirmed_minor: 0,
      counted_minor: 600_000,
      days: 0,
      last_read_at: null,
    };
    expect(countedLine(c, "INR")).toBe("₹6,000.00 set aside for its launch, waiting for an approval or for the platform");
    // r3-02: its line names a simulated account, so it is counted as demo money.
    expect(demoCountedMinor([c], [{ id: "demo", data_realm: "demo" }])).toBe(600_000);
  });

  it("shows a reservation a budget change replaced as replaced, with what it still counts", () => {
    const row = { status: "committed" as const, replaced_from: "2026-12-25", replaced_applied: true, counted_minor: 0 };
    expect(replacedShown(row)).toEqual({
      label: "Replaced",
      tone: "neutral",
      counted: 0,
      line: ", replaced by the budget change from 25 Dec 2026: it counts only its days before then",
    });
    expect(replacedShown({ ...row, replaced_applied: false })).toEqual({
      label: "Used",
      tone: "success",
      counted: null,
      line: ", a budget change replaces it from 25 Dec 2026 once that change runs; until then it still counts",
    });
    expect(replacedShown({ ...row, replaced_from: null })).toBeNull();
    expect(replacedShown({ ...row, status: "released" })).toBeNull();
  });

  it("reads the new-budget form as the API takes it", () => {
    const parsed = readBudgetForm(form({ ...NEW, protected: "on", channel: "meta_ads" }), BRAND);
    expect(parsed.body).toEqual({
      name: "Paid media",
      brand_id: BRAND,
      channel: "meta_ads",
      campaign_id: null,
      period: "month",
      starts_on: "2027-01-01",
      ends_on: null,
      time_zone: "Asia/Kolkata",
      limit_minor: 50_000_050,
      currency: "INR",
      hard: true,
      protected: true,
      note: null,
    });
    const org = readBudgetForm(form({ ...NEW, where: "org", hard: "soft" }), BRAND);
    expect([org.body?.brand_id, org.body?.hard, org.body?.protected]).toEqual([null, false, false]);
  });

  it.each([
    [{ name: "" }, "Give the budget a name of up to 120 characters."],
    [{ period: "fortnight" }, "Choose how often the limit applies."],
    [{ period: "total" }, "A budget in total needs its last day."],
    [{ ends_on: "2026-12-31" }, "The last day is before the first."],
    [{ currency: "rupees" }, "Enter a three-letter currency code, for example INR."],
    [{ limit: "0" }, "Enter the limit in INR, for example 50000.00."],
    [{ limit: "10.005" }, "INR has at most 2 decimals, for example 50000.00."],
    [{ currency: "KWD", limit: "1.2345" }, "KWD has at most 3 decimals, for example 50000.000."],
    [{ currency: "XYZ" }, "XYZ is not a currency code. Use one such as INR or USD."],
    [{ currency: "JPY", limit: "5000.5" }, "JPY has no decimals: enter a whole number, for example 50000."],
    [{ currency: "JPY", limit: "5000.0" }, undefined],
    [{ limit: "10000000000001" }, "The most a budget can be is ₹1,00,00,00,00,00,000.00."],
    [{ channel: "Meta Ads" }, "Choose the ad platform from the list, or all of them."],
    [{ time_zone: "Mars/Base" }, "Choose the time zone from the list."],
    [{ where: "org", campaign_id: "c" }, "A campaign's budget belongs to this brand."],
  ])("refuses %o", (change, error) => {
    expect(readBudgetForm(form({ ...NEW, ...change }), BRAND).error).toBe(error);
  });

  it("reads a change and knows when it loosens the budget", () => {
    const before = { limit_minor: 100_000, hard: true, protected: true, currency: "INR" } as Budget;
    const change = readChangeForm(form({ version: "3", name: "Paid", limit: "500", hard: "hard", protected: "on" }), before);
    expect(change.body).toEqual({ version: 3, name: "Paid", limit_minor: 50_000, hard: true, protected: true, note: null });
    expect(loosens(before, change.body!)).toBe(false);
    expect(loosens(before, { ...change.body!, limit_minor: 100_001 })).toBe(true);
    expect(loosens(before, { ...change.body!, hard: false })).toBe(true);
    expect(loosens(before, { ...change.body!, protected: false })).toBe(true);
    expect(readChangeForm(form({ version: "x", name: "P", limit: "1" }), before).error).toBe("Refresh the page and try again.");
  });

  it("offers ad platforms and time zones to pick from", () => {
    expect(channelOptions(["meta_ads", "email", "linkedin_ads"])).toEqual([
      { value: "meta_ads", label: "Meta Ads" },
      { value: "google_ads", label: "Google Ads" },
      { value: "linkedin_ads", label: "linkedin_ads" },
    ]);
    // t4-16: a connected WhatsApp number makes a WhatsApp budget possible in the form.
    expect(channelOptions(["meta_ads", "whatsapp"])).toContainEqual({ value: "whatsapp", label: "WhatsApp messages" });
    expect(channelOptions(["meta_ads"]).map((c) => c.value)).not.toContain("whatsapp");
    const zones = timeZoneOptions("Asia/Kolkata");
    expect(zones).toContainEqual({ value: "Asia/Kolkata", label: "Kolkata (Asia/Kolkata)" });
    expect(zones).toContainEqual({ value: "UTC", label: "UTC" });
    expect(knownTimeZone("America/New_York")).toBe(true);
    expect(knownTimeZone("Mars/Base")).toBe(false);
    expect(budgetProblem({ title: "unknown time zone 'Mars/Base'", status: 422, code: "invalid_budget" }).error).toBe(
      "Choose the time zone from the list.",
    );
  });

  it("tells how much of what is used comes from simulated ad accounts", () => {
    const accounts = [
      { id: "demo", data_realm: "demo" },
      { id: "live", data_realm: "live" },
    ];
    const spend = [
      { integration_account_id: "demo", counted_minor: 5_614_081 },
      { integration_account_id: "demo", counted_minor: 5_550_002 },
      { integration_account_id: "live", counted_minor: 100_000 },
      { integration_account_id: null, counted_minor: 9_999 },
    ];
    expect(demoCountedMinor(spend, accounts)).toBe(11_164_083);
    expect(demoCountedMinor(spend, [{ id: "live", data_realm: "live" }])).toBe(0);
    expect(demoLine(11_164_083, "INR")).toBe(
      "₹1,11,640.83 of what is used comes from simulated ad accounts, and counts against this limit like real spend",
    );
  });

  it("finds the other brands of an org-wide budget, to read their simulated accounts too", () => {
    // tester-c #6: the Second brand's demo spend counted only when opened from Second.
    const spend = [
      { brand_id: "main", integration_account_id: "meta", counted_minor: 3_923_796 },
      { brand_id: "second", integration_account_id: "google", counted_minor: 4_606_924 },
      { brand_id: "second", integration_account_id: "google", counted_minor: 0 },
      { brand_id: null, integration_account_id: null, counted_minor: 100 },
    ];
    expect(otherBrands(spend, "main")).toEqual(["second"]);
    expect(otherBrands(spend, "second")).toEqual(["main"]);
    const accounts = [
      { id: "meta", data_realm: "demo" },
      { id: "google", data_realm: "demo" },
    ];
    expect(demoCountedMinor(spend, accounts)).toBe(8_530_720);
  });

  it("explains the API's refusals", () => {
    expect(problemState({ type: "about:blank", title: "t", status: 409, code: "version_conflict" }).error).toBe(
      "Someone changed this budget since the page loaded. Refresh the page and try again.",
    );
    expect(problemState({ type: "about:blank", title: "t", status: 409, code: "budget_retired" }).error).toBe(
      "This budget is retired, so it can no longer change.",
    );
    expect(budgetMessage("created")).toMatch(/^Budget made\./);
    expect(budgetMessage(["created"])).toBeUndefined();
  });

  it("says what reached a hard budget and what it did to its campaigns", () => {
    const stop = { spent_minor: 5_231_000, limit_minor: 5_000_000, currency: "INR", kind: "estimated" } as const;
    expect(reachedLine(stop)).toBe("₹52,310.00 reported of ₹50,000.00 (estimated: the platform may still revise it)");
    expect(reachedLine({ ...stop, kind: "confirmed" })).toBe("₹52,310.00 reported of ₹50,000.00");
    expect(stoppedLine({ paused: 1, failed: 0, settled_at: "x" })).toBe("1 campaign paused.");
    expect(stoppedLine({ paused: 2, failed: 1, settled_at: "x" })).toBe(
      "2 campaigns paused; 1 could not be paused: pause it in the ad account.",
    );
    expect(stoppedLine({ paused: 0, failed: 0, settled_at: null })).toBe("Its campaigns are being paused.");
    expect(stoppedLine({ paused: 0, failed: 0, settled_at: "x" })).toBe("No campaign under it was running.");
  });
});

describe("budget pace", () => {
  const w = { end: "2027-02-01", limit_minor: 10_000_000 };
  const base = { classification: "forecast" as const, days_total: 31, days_elapsed: 10, used_percent: 60, threshold: 50 };

  it("names the day a budget runs out when that is early", async () => {
    const { paceLine, paceBadge } = await import("@/lib/budgets");
    const pace = { ...base, status: "runs_out_early" as const, daily_rate_minor: 600_000, runs_out_on: "2027-01-17", projected_used_minor: 18_600_000 };
    expect(paceLine(pace, w, "INR")).toBe(
      "At this rate (about ₹6,000.00 a day) the budget is spent by 17 Jan 2027, before its last day, 31 Jan 2027.",
    );
    // The real share, not the 50% threshold it crossed.
    expect(paceBadge(pace)).toEqual({ label: "60% used", tone: "info" });
  });

  it("says what is left when on track, and nothing without a forecast", async () => {
    const { paceLine, paceBadge } = await import("@/lib/budgets");
    const on = { ...base, status: "on_track" as const, used_percent: 30, threshold: null, daily_rate_minor: 300_000, runs_out_on: null, projected_used_minor: 9_300_000 };
    expect(paceLine(on, w, "INR")).toBe("At this rate (about ₹3,000.00 a day) about ₹7,000.00 is left on 31 Jan 2027.");
    expect(paceBadge(on)).toBeNull();
    const none = { ...base, status: "nothing_used" as const, used_percent: 0, threshold: null, daily_rate_minor: null, runs_out_on: null, projected_used_minor: null };
    expect(paceLine(none, w, "INR")).toBeNull();
    expect(paceLine(null, w, "INR")).toBeNull();
    expect(paceBadge({ ...none, status: "spent" as const, used_percent: 100, threshold: 100 })).toEqual({ label: "Limit reached", tone: "danger" });
    expect(paceBadge({ ...none, status: "spent" as const, used_percent: 120, threshold: 100 })).toEqual({
      label: "Over the limit (120% used)",
      tone: "danger",
    });
    expect(paceBadge({ ...on, used_percent: 95, threshold: 80 })).toEqual({ label: "95% used", tone: "warning" });
    expect(paceBadge({ ...on, used_percent: 58, threshold: 50 })).toEqual({ label: "58% used", tone: "info" });
  });

  it("does not read money set aside at launch as a daily rate", async () => {
    const { paceLine, paceIsForecast, paceBadge } = await import("@/lib/budgets");
    // Launch day of a month-long campaign: ₹60,000 held of ₹1,00,000, all for the days to come.
    const launch = { ...base, status: "on_track" as const, days_elapsed: 1, daily_rate_minor: null, runs_out_on: null, projected_used_minor: 6_000_000 };
    expect(paceLine(launch, w, "INR")).toBe(
      "What is used here is money set aside, not spending reported yet, so it is not a daily rate. ₹40,000.00 is left for anything new.",
    );
    expect(paceIsForecast(launch)).toBe(false);
    expect(paceBadge(launch)).toEqual({ label: "60% used", tone: "info" });
    // A line read from a rate is still said to be a forecast.
    expect(paceIsForecast({ ...launch, daily_rate_minor: 100_000, projected_used_minor: 9_000_000 })).toBe(true);
    expect(paceIsForecast({ ...launch, status: "spent" as const, daily_rate_minor: 100_000 })).toBe(false);
    expect(paceIsForecast(null)).toBe(false);
  });
});
