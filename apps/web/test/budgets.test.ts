import { describe, expect, it } from "vitest";

import {
  type Budget,
  budgetMessage,
  dayBefore,
  leftLine,
  loosens,
  periodLabel,
  readBudgetForm,
  readChangeForm,
  scopeLabel,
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
      "Brand Main, meta_ads channel, campaign Diwali",
    );
  });

  it("writes out what is used and left, and what an approval let pass", () => {
    const w = { start: "2027-01-01", end: "2027-02-01", limit_minor: 500_000, held_minor: 20_000, committed_minor: 30_000, remaining_minor: 450_000 };
    expect(usedLine(w, "INR")).toBe("₹500.00 used of ₹5,000.00");
    expect(leftLine(w, "INR")).toBe("₹4,500.00 left");
    expect(usedPercent(w)).toBe(10);
    const over = { ...w, held_minor: 530_000, remaining_minor: -60_000 };
    expect(leftLine(over, "INR")).toBe("₹600.00 over, with approval");
    expect(usedPercent(over)).toBe(100);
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
    [{ limit: "10.005" }, "Enter the limit in INR, for example 50000.00."],
    [{ channel: "Meta Ads" }, "Write the channel as the platform is named in integrations, for example meta_ads."],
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
});
